from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from google import genai
from google.genai import types

from pokemon_card_localizer.config import DATA_DIR, GEMINI_UPLOAD_WORKERS, ensure_data_dirs
from pokemon_card_localizer.pipeline.image_utils import load_image_bytes_for_model
from pokemon_card_localizer.sources.catalog_store import CatalogStore


class GeminiFileCache:
    """Cache Gemini File API uploads by local image fingerprint to avoid re-uploads."""

    def __init__(
        self,
        client: genai.Client,
        store: CatalogStore | None = None,
        tmp_dir: Path | None = None,
    ) -> None:
        ensure_data_dirs()
        self.client = client
        self.store = store or CatalogStore()
        self.tmp_dir = tmp_dir or (DATA_DIR / "tmp" / "gemini_uploads")
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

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
        suffix = ".jpg" if mime == "image/jpeg" else ".png"
        tmp_path = self.tmp_dir / f"{self.fingerprint(image_path)}{suffix}"
        tmp_path.write_bytes(image_bytes)

        uploaded = self.client.files.upload(
            file=str(tmp_path),
            config=types.UploadFileConfig(mime_type=mime),
        )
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

    def upload_many(self, image_paths: list[Path], workers: int | None = None) -> dict[Path, tuple[str, str]]:
        pool = workers if workers is not None else GEMINI_UPLOAD_WORKERS
        results: dict[Path, tuple[str, str]] = {}
        if not image_paths:
            return results

        if pool <= 1:
            for path in image_paths:
                results[path] = self.upload_image(path)
            return results

        with ThreadPoolExecutor(max_workers=pool) as executor:
            futures = {executor.submit(self.upload_image, path): path for path in image_paths}
            for future in as_completed(futures):
                path = futures[future]
                results[path] = future.result()
        return results
