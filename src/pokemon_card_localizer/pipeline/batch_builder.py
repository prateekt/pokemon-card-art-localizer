from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
from pokemon_card_localizer.config import BATCH_BUILD_WORKERS, OUTPUT_DIR
from pokemon_card_localizer.models import CardRecord, LocationAnnotation
from pokemon_card_localizer.sources.gemini_file_cache import GeminiFileCache


def inline_json_schema(schema: dict) -> dict:
    """Resolve $ref / $defs for Gemini batch JSONL (batch API rejects $ref)."""
    root = copy.deepcopy(schema)
    defs = root.pop("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                ref_key = node["$ref"].split("/")[-1]
                if ref_key not in defs:
                    raise KeyError(f"Unresolved schema ref: {node['$ref']}")
                return resolve(copy.deepcopy(defs[ref_key]))
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(root)


class BatchBuilder:
    def __init__(
        self,
        store,
        reference_agent: ReferenceAgent,
        system_prompt: str,
        user_template: str,
        client=None,
        file_cache: GeminiFileCache | None = None,
    ) -> None:
        self.store = store
        self.reference_agent = reference_agent
        self.system_prompt = system_prompt
        self.user_template = user_template
        self.client = client
        self.file_cache = file_cache
        self.last_count = 0
        self._response_schema_json = self._build_response_schema()

    def _build_response_schema(self) -> dict:
        schema = inline_json_schema(LocationAnnotation.model_json_schema())
        return self._uppercase_schema_types(schema)

    @staticmethod
    def _uppercase_schema_types(obj):
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k == "type" and isinstance(v, str):
                    out[k] = v.upper()
                else:
                    out[k] = BatchBuilder._uppercase_schema_types(v)
            return out
        if isinstance(obj, list):
            return [BatchBuilder._uppercase_schema_types(x) for x in obj]
        return obj

    def _build_request_line(
        self,
        card: CardRecord,
        file_uri: str,
        mime_type: str,
        context_json: str,
    ) -> dict:
        user_text = self.user_template.format(context_json=context_json)
        return {
            "key": card.id,
            "request": {
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"text": user_text},
                            {
                                "file_data": {
                                    "mime_type": mime_type,
                                    "file_uri": file_uri,
                                }
                            },
                        ],
                    }
                ],
                "system_instruction": {"parts": [{"text": self.system_prompt}]},
                "generation_config": {
                    "response_mime_type": "application/json",
                    "response_schema": self._response_schema_json,
                },
            },
        }

    def _prepare_cards(self, cards: list[CardRecord]) -> list[tuple[CardRecord, str, str, str]]:
        if not cards:
            return []

        if not self.file_cache:
            raise ValueError("GeminiFileCache is required for scalable batch builds")

        image_paths = [Path(card.image_path) for card in cards if card.image_path]
        uploads = self.file_cache.upload_many(image_paths)

        def build_row(card: CardRecord) -> tuple[CardRecord, str, str, str] | None:
            if not card.image_path:
                return None
            path = Path(card.image_path)
            file_uri, mime = uploads[path]
            context = self.reference_agent.context_to_json(card)
            return card, file_uri, mime, context

        workers = min(BATCH_BUILD_WORKERS, max(1, len(cards)))
        prepared: list[tuple[CardRecord, str, str, str]] = []
        if workers <= 1:
            for card in cards:
                row = build_row(card)
                if row:
                    prepared.append(row)
            return prepared

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(build_row, card): card for card in cards}
            for future in as_completed(futures):
                row = future.result()
                if row:
                    prepared.append(row)
        prepared.sort(key=lambda r: (r[0].set_name, r[0].number or ""))
        return prepared

    def build_jsonl(
        self,
        cards: list[CardRecord],
        outfile: Path | None = None,
    ) -> Path:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out = outfile or OUTPUT_DIR / "batch_requests.jsonl"
        prepared = self._prepare_cards(cards)
        count = 0
        with out.open("w") as f:
            for card, file_uri, mime, context in prepared:
                request = self._build_request_line(card, file_uri, mime, context)
                f.write(json.dumps(request) + "\n")
                count += 1
        self.last_count = count
        return out

    def chunk_cards(self, cards: list[CardRecord], chunk_size: int) -> list[list[CardRecord]]:
        if chunk_size <= 0:
            return [cards]
        return [cards[i : i + chunk_size] for i in range(0, len(cards), chunk_size)]
