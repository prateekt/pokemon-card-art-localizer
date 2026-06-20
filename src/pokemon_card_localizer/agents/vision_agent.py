from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from google import genai
from google.genai import types

from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
from pokemon_card_localizer.config import (
    ANNOTATION_MODEL,
    ANNOTATION_WORKERS,
    GEMINI_API_KEY,
    OUTPUT_DIR,
    PROMPTS_DIR,
)
from pokemon_card_localizer.models import CardStatus, LocationAnnotation
from pokemon_card_localizer.pipeline.image_utils import load_image_bytes_for_model
from pokemon_card_localizer.sources.catalog_store import CatalogStore


class VisionAgent:
    def __init__(
        self,
        store: CatalogStore | None = None,
        reference_agent: ReferenceAgent | None = None,
    ) -> None:
        if not GEMINI_API_KEY:
            raise ValueError("GEMINI_API_KEY is required for annotation")
        self.store = store or CatalogStore()
        self.reference_agent = reference_agent or ReferenceAgent()
        self.client = genai.Client(api_key=GEMINI_API_KEY)
        self.system_prompt = (PROMPTS_DIR / "location_vision_system.txt").read_text()
        self.user_template = (PROMPTS_DIR / "location_vision_user.txt").read_text()
        self._response_schema = LocationAnnotation.model_json_schema()

    def _response_schema(self) -> dict:
        return self._response_schema

    def build_request_parts(self, card_id: str, context_json: str, image_path: Path) -> list[types.Part]:
        user_text = self.user_template.format(context_json=context_json)
        image_bytes, mime = load_image_bytes_for_model(image_path)
        return [
            types.Part.from_text(text=user_text),
            types.Part.from_bytes(data=image_bytes, mime_type=mime),
        ]

    def annotate_card_realtime(self, card_id: str) -> LocationAnnotation:
        card = self.store.get_card(card_id)
        if not card or not card.image_path:
            raise ValueError(f"Card not found or missing image: {card_id}")
        if self.store.has_successful_vision(card_id):
            cached = self.store.get_vision_annotation(card_id)
            if cached:
                return LocationAnnotation.model_validate_json(cached)
        context = self.reference_agent.context_to_json(card)
        parts = self.build_request_parts(card_id, context, Path(card.image_path))
        response = self.client.models.generate_content(
            model=ANNOTATION_MODEL,
            contents=[types.Content(role="user", parts=parts)],
            config=types.GenerateContentConfig(
                system_instruction=self.system_prompt,
                response_mime_type="application/json",
                response_schema=self._response_schema(),
            ),
        )
        raw = response.text or ""
        annotation = LocationAnnotation.model_validate_json(raw)
        self.store.save_vision_result(card_id, raw, annotation.model_dump_json(), "done")
        self.store.update_card_status(card_id, CardStatus.BATCHED)
        return annotation

    def _annotate_one(self, card_id: str) -> tuple[str, bool, str]:
        try:
            ann = self.annotate_card_realtime(card_id)
            return card_id, True, ann.primary_location_name
        except Exception as exc:
            self.store.save_vision_result(card_id, str(exc), "{}", "failed")
            self.store.update_card_status(card_id, CardStatus.FAILED)
            return card_id, False, str(exc)

    def annotate_pilot(self, limit: int = 50, workers: int | None = None) -> int:
        cards = self.store.get_cards_pending_annotation(limit=limit)
        if not cards:
            return 0
        pool_size = workers if workers is not None else ANNOTATION_WORKERS
        count = 0
        if pool_size <= 1:
            for card in cards:
                card_id, ok, detail = self._annotate_one(card.id)
                if ok:
                    count += 1
                    print(f"Annotated {card_id}: {detail}")
                else:
                    print(f"Failed {card_id}: {detail}")
            return count

        with ThreadPoolExecutor(max_workers=pool_size) as executor:
            futures = {executor.submit(self._annotate_one, card.id): card for card in cards}
            for future in as_completed(futures):
                card_id, ok, detail = future.result()
                if ok:
                    count += 1
                    print(f"Annotated {card_id}: {detail}")
                else:
                    print(f"Failed {card_id}: {detail}")
        return count

    def submit_batch(
        self,
        limit: int | None = None,
        display_name: str = "pokemon-location-batch",
    ) -> str:
        from pokemon_card_localizer.pipeline.batch_builder import BatchBuilder

        builder = BatchBuilder(
            store=self.store,
            reference_agent=self.reference_agent,
            system_prompt=self.system_prompt,
            user_template=self.user_template,
        )
        jsonl_path = builder.build_jsonl(limit=limit)
        uploaded = self.client.files.upload(file=str(jsonl_path))
        batch_job = self.client.batches.create(
            model=ANNOTATION_MODEL,
            src=uploaded.name,
            config={"display_name": display_name},
        )
        self.store.log_job(
            "gemini_batch",
            batch_job.name,
            batch_job.state.name if batch_job.state else "UNKNOWN",
            {"jsonl_path": str(jsonl_path), "card_count": builder.last_count},
        )
        return batch_job.name

    def poll_batch(self, job_name: str, poll_interval: int = 30) -> str:
        while True:
            batch_job = self.client.batches.get(name=job_name)
            state = batch_job.state.name if batch_job.state else "UNKNOWN"
            print(f"Batch {job_name}: {state}")
            if state in {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED"}:
                self.store.log_job("gemini_batch", job_name, state, {})
                return state
            time.sleep(poll_interval)

    def parse_batch_results(self, job_name: str) -> int:
        from pokemon_card_localizer.pipeline.result_parser import ResultParser

        batch_job = self.client.batches.get(name=job_name)
        parser = ResultParser(store=self.store)
        if batch_job.dest and batch_job.dest.file_name:
            result_file = self.client.files.download(file=batch_job.dest.file_name)
            return parser.parse_jsonl_bytes(result_file, model=ANNOTATION_MODEL)
        if batch_job.dest and batch_job.dest.inlined_responses:
            return parser.parse_inline_responses(batch_job.dest.inlined_responses)
        raise ValueError("No batch output found")
