from __future__ import annotations

import hashlib
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from google import genai
from google.genai import types
from google.genai.errors import ClientError

from pokemon_card_localizer.config import (
    DATA_DIR,
    GEMINI_API_KEY,
    GEMINI_UPLOAD_WORKERS,
    ensure_data_dirs,
)
from pokemon_card_localizer.pipeline.image_utils import load_image_bytes_for_model
from pokemon_card_localizer.pipeline.job_checkpoint import log_progress
from pokemon_card_localizer.sources.catalog_store import CatalogStore

UPLOAD_MAX_ATTEMPTS = 5
_thread_local = threading.local()


class GeminiFileCache:
    """Cache Gemini File API uploads by local image fingerprint to avoid re-uploads."""

    def __init__(
        self,
        client: genai.Client | None = None,
        store: CatalogStore | None = None,
        tmp_dir: Path | None = None,
        api_key: str | None = None,
    ) -> None:
        ensure_data_dirs()
        self._shared_client = client
        self._api_key = api_key or GEMINI_API_KEY
        self.store = store or CatalogStore()
        self.tmp_dir = tmp_dir or (DATA_DIR / "tmp" / "gemini_uploads")
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    def _client(self) -> genai.Client:
        """One client per thread — the SDK is not safe for concurrent uploads."""
        if self._shared_client is not None and threading.current_thread() is threading.main_thread():
            return self._shared_client
        client = getattr(_thread_local, "client", None)
        if client is None:
            if not self._api_key:
                raise ValueError("GEMINI_API_KEY is required for file uploads")
            client = genai.Client(api_key=self._api_key)
            _thread_local.client = client
        return client

    @staticmethod
    def fingerprint(image_path: Path) -> str:
        stat = image_path.stat()
        raw = f"{image_path.resolve()}:{stat.st_mtime_ns}:{stat.st_size}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def get_cached(self, image_path: Path) -> tuple[str, str] | None:
        key = self.fingerprint(image_path)
        row = self.store.get_gemini_file_cache(key)
        if row:
            return row["file_uri"], row["mime_type"]
        return None

    def upload_image(self, image_path: Path) -> tuple[str, str]:
        cached = self.get_cached(image_path)
        if cached:
            return cached

        image_bytes, mime = load_image_bytes_for_model(image_path)
        if not image_bytes:
            raise RuntimeError(f"Empty image payload for {image_path}")

        suffix = ".jpg" if mime == "image/jpeg" else ".png"
        tmp_path = self.tmp_dir / f"{self.fingerprint(image_path)}_{uuid.uuid4().hex}{suffix}"
        try:
            tmp_path.write_bytes(image_bytes)
            uploaded = self._upload_with_retry(tmp_path, mime)
        finally:
            tmp_path.unlink(missing_ok=True)

        file_uri = uploaded.uri
        if not file_uri:
            raise RuntimeError(f"Gemini upload returned no URI for {image_path}")

        self.store.save_gemini_file_cache(
            cache_key=self.fingerprint(image_path),
            image_path=str(image_path),
            file_uri=file_uri,
            mime_type=mime,
        )
        return file_uri, mime

    def _upload_with_retry(self, tmp_path: Path, mime: str):
        last_error: Exception | None = None
        for attempt in range(1, UPLOAD_MAX_ATTEMPTS + 1):
            try:
                return self._client().files.upload(
                    file=str(tmp_path),
                    config=types.UploadFileConfig(mime_type=mime),
                )
            except ClientError as exc:
                last_error = exc
                if attempt >= UPLOAD_MAX_ATTEMPTS:
                    break
                time.sleep(min(2**attempt, 30))
        raise RuntimeError(f"Gemini upload failed for {tmp_path}") from last_error

    def upload_many(self, image_paths: list[Path], workers: int | None = None) -> dict[Path, tuple[str, str]]:
        pool = workers if workers is not None else GEMINI_UPLOAD_WORKERS
        results: dict[Path, tuple[str, str]] = {}
        if not image_paths:
            return results

        total = len(image_paths)
        done = 0

        def _one(path: Path) -> tuple[Path, tuple[str, str]]:
            return path, self.upload_image(path)

        if pool <= 1:
            for path in image_paths:
                results[path] = self.upload_image(path)
                done += 1
                if done == total or done % 25 == 0:
                    log_progress(f"  Gemini uploads {done}/{total}")
            return results

        with ThreadPoolExecutor(max_workers=pool) as executor:
            futures = {executor.submit(_one, path): path for path in image_paths}
            for future in as_completed(futures):
                path, uploaded = future.result()
                results[path] = uploaded
                done += 1
                if done == total or done % 25 == 0:
                    log_progress(f"  Gemini uploads {done}/{total}")
        return results
