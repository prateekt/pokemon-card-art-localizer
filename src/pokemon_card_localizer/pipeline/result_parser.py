from __future__ import annotations

import json

from pokemon_card_localizer.config import ANNOTATION_MODEL
from pokemon_card_localizer.models import CardStatus, LocationAnnotation
from pokemon_card_localizer.sources.catalog_store import CatalogStore


class ResultParser:
    def __init__(self, store: CatalogStore | None = None) -> None:
        self.store = store or CatalogStore()

    def _save_success(self, card_id: str, raw: str) -> None:
        annotation = LocationAnnotation.model_validate_json(raw)
        self.store.save_vision_result(card_id, raw, annotation.model_dump_json(), "done")
        self.store.update_card_status(card_id, CardStatus.DONE)

    def _save_failure(self, card_id: str, raw: str) -> None:
        self.store.save_vision_result(card_id, raw, "{}", "failed")
        self.store.update_card_status(card_id, CardStatus.FAILED)

    def parse_inline_responses(self, inlined_responses) -> int:
        count = 0
        for idx, inline in enumerate(inlined_responses):
            key = getattr(inline, "key", None) or f"request-{idx}"
            if inline.response and inline.response.text:
                self._save_success(key, inline.response.text)
                count += 1
            elif inline.error:
                self._save_failure(key, str(inline.error))
        return count

    def parse_jsonl_bytes(self, data: bytes, model: str = ANNOTATION_MODEL) -> int:
        count = 0
        text = data.decode("utf-8") if isinstance(data, bytes) else data
        for line in text.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = row.get("key") or row.get("custom_id")
            response = row.get("response") or {}
            candidates = response.get("candidates") or []
            if candidates:
                parts = candidates[0].get("content", {}).get("parts") or []
                raw = "".join(p.get("text", "") for p in parts if "text" in p)
                if raw:
                    self._save_success(key, raw)
                    count += 1
                    continue
            error = row.get("error") or response.get("error")
            self._save_failure(key, json.dumps(error or row))
        return count
