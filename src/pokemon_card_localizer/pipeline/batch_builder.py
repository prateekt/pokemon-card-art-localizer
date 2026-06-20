from __future__ import annotations

import json
from pathlib import Path

from google.genai import types

from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
from pokemon_card_localizer.pipeline.image_utils import load_image_bytes_for_model
from pokemon_card_localizer.sources.catalog_store import CatalogStore


class BatchBuilder:
    def __init__(
        self,
        store: CatalogStore,
        reference_agent: ReferenceAgent,
        system_prompt: str,
        user_template: str,
    ) -> None:
        self.store = store
        self.reference_agent = reference_agent
        self.system_prompt = system_prompt
        self.user_template = user_template
        self.last_count = 0

    def _response_schema(self) -> dict:
        schema = LocationAnnotation.model_json_schema()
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

    def build_jsonl(self, limit: int | None = None, outfile: Path | None = None) -> Path:
        from pokemon_card_localizer.config import OUTPUT_DIR

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out = outfile or OUTPUT_DIR / "batch_requests.jsonl"
        cards = self.store.get_cards_pending_annotation(limit=limit)
        count = 0
        with out.open("w") as f:
            for card in cards:
                if not card.image_path:
                    continue
                context = self.reference_agent.context_to_json(card)
                user_text = self.user_template.format(context_json=context)
                image_path = Path(card.image_path)
                image_bytes, mime = load_image_bytes_for_model(image_path)
                image_b64 = __import__("base64").b64encode(image_bytes).decode("ascii")
                request = {
                    "key": card.id,
                    "request": {
                        "contents": [
                            {
                                "role": "user",
                                "parts": [
                                    {"text": user_text},
                                    {
                                        "inline_data": {
                                            "mime_type": mime,
                                            "data": image_b64,
                                        }
                                    },
                                ],
                            }
                        ],
                        "system_instruction": {"parts": [{"text": self.system_prompt}]},
                        "generation_config": {
                            "response_mime_type": "application/json",
                            "response_schema": self._response_schema(),
                        },
                    },
                }
                f.write(json.dumps(request) + "\n")
                self.store.update_card_status(card.id, CardStatus.BATCHED)
                count += 1
        self.last_count = count
        return out
