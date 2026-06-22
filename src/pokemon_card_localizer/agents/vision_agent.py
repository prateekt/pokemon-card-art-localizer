from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from google import genai
from google.genai import types

from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
from pokemon_card_localizer.config import (
    ANNOTATION_MODEL,
    ANNOTATION_WORKERS,
    BATCH_CHUNK_SIZE,
    BATCH_POLL_INTERVAL,
    BATCH_STALE_MINUTES,
    GEMINI_API_KEY,
    OUTPUT_DIR,
    PROMPTS_DIR,
)
from pokemon_card_localizer.models import CardStatus, LocationAnnotation
from pokemon_card_localizer.pipeline.image_utils import load_image_bytes_for_model
from pokemon_card_localizer.pipeline.job_checkpoint import log_progress, save_checkpoint
from pokemon_card_localizer.sources.catalog_store import CatalogStore
from pokemon_card_localizer.sources.gemini_file_cache import GeminiFileCache

BATCH_SUBMIT_MAX_ATTEMPTS = 5


@dataclass
class BatchChunkResult:
    job_name: str
    card_ids: list[str]
    jsonl_path: str
    state: str
    parsed: int = 0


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
        self.file_cache = GeminiFileCache(client=self.client, store=self.store)
        self.system_prompt = (PROMPTS_DIR / "location_vision_system.txt").read_text()
        self.user_template = (PROMPTS_DIR / "location_vision_user.txt").read_text()
        self._response_schema = LocationAnnotation.model_json_schema()

    def _response_schema(self) -> dict:
        return self._response_schema

    def build_request_parts(self, card_id: str, context_json: str, image_path):
        from pathlib import Path

        from google.genai import types

        user_text = self.user_template.format(context_json=context_json)
        image_bytes, mime = load_image_bytes_for_model(Path(image_path))
        return [
            types.Part.from_text(text=user_text),
            types.Part.from_bytes(data=image_bytes, mime_type=mime),
        ]

    def annotate_card_realtime(self, card_id: str) -> LocationAnnotation:
        from pathlib import Path

        from google.genai import types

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
        self.store.update_card_status(card_id, CardStatus.DONE)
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
        from concurrent.futures import ThreadPoolExecutor, as_completed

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

    def _make_builder(self):
        from pokemon_card_localizer.pipeline.batch_builder import BatchBuilder

        return BatchBuilder(
            store=self.store,
            reference_agent=self.reference_agent,
            system_prompt=self.system_prompt,
            user_template=self.user_template,
            client=self.client,
            file_cache=self.file_cache,
        )

    def submit_batch(
        self,
        limit: int | None = None,
        display_name: str = "pokemon-location-batch",
        chunk_size: int | None = None,
    ) -> str:
        jobs = self.submit_batch_chunks(limit=limit, display_name=display_name, chunk_size=chunk_size)
        if not jobs:
            raise ValueError("No pending cards for batch submission")
        if len(jobs) > 1:
            print(f"Submitted {len(jobs)} batch chunks ({sum(len(j.card_ids) for j in jobs)} cards)")
        return jobs[0].job_name

    def _submit_jsonl_batch(
        self,
        jsonl_path,
        chunk_name: str,
    ):
        from google.genai.errors import ClientError

        last_error: Exception | None = None
        for attempt in range(1, BATCH_SUBMIT_MAX_ATTEMPTS + 1):
            try:
                uploaded = self.client.files.upload(
                    file=str(jsonl_path),
                    config=types.UploadFileConfig(mime_type="application/json"),
                )
                batch_job = self.client.batches.create(
                    model=ANNOTATION_MODEL,
                    src=uploaded.name,
                    config={"display_name": chunk_name},
                )
                return batch_job
            except ClientError as exc:
                last_error = exc
                if attempt >= BATCH_SUBMIT_MAX_ATTEMPTS:
                    break
                log_progress(f"  Batch submit retry {attempt}/{BATCH_SUBMIT_MAX_ATTEMPTS}: {exc}")
                time.sleep(min(2**attempt, 30))
        raise RuntimeError(f"Failed to submit batch {chunk_name}") from last_error

    def submit_batch_chunks(
        self,
        limit: int | None = None,
        display_name: str = "pokemon-location-batch",
        chunk_size: int | None = None,
        max_chunks: int | None = None,
    ) -> list[BatchChunkResult]:
        from pokemon_card_localizer.pipeline.batch_builder import BatchBuilder

        reset = self.store.reset_orphan_batched_cards()
        if reset:
            log_progress(f"Reset {reset} orphan BATCHED cards to IMAGE_DOWNLOADED")

        pending = self.store.get_cards_pending_annotation(limit=limit)
        if not pending:
            return []

        size = chunk_size or BATCH_CHUNK_SIZE
        builder = self._make_builder()
        chunks = builder.chunk_cards(pending, size)
        if max_chunks is not None:
            chunks = chunks[:max_chunks]
        results: list[BatchChunkResult] = []

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        for idx, chunk in enumerate(chunks):
            card_ids = [c.id for c in chunk]
            jsonl_path = OUTPUT_DIR / f"batch_requests_{int(time.time())}_{idx:04d}.jsonl"
            log_progress(f"Building batch chunk ({len(chunk)} cards, {len(pending)} pending)...")
            builder.build_jsonl(chunk, outfile=jsonl_path)
            log_progress(f"  JSONL size: {jsonl_path.stat().st_size / 1e6:.1f} MB")

            chunk_name = f"{display_name}-{idx + 1:04d}"
            batch_job = self._submit_jsonl_batch(jsonl_path, chunk_name)
            state = batch_job.state.name if batch_job.state else "UNKNOWN"
            self.store.update_cards_status(card_ids, CardStatus.BATCHED)
            self.store.log_job(
                "gemini_batch",
                batch_job.name,
                state,
                {
                    "jsonl_path": str(jsonl_path),
                    "card_count": len(chunk),
                    "card_ids": card_ids,
                    "chunk_index": idx,
                },
            )
            results.append(
                BatchChunkResult(
                    job_name=batch_job.name,
                    card_ids=card_ids,
                    jsonl_path=str(jsonl_path),
                    state=state,
                )
            )
            save_checkpoint(batch_chunk_submitted=batch_job.name, cards=len(card_ids))
            log_progress(f"Submitted {batch_job.name} ({len(chunk)} cards)")
        return results

    def _recover_stale_batch_jobs(self) -> int:
        """Cancel Gemini batch jobs stuck in RUNNING and reset their cards for resubmit."""
        from datetime import datetime, timezone

        recovered = 0
        now = datetime.now(timezone.utc)
        for row in self.store.get_incomplete_batch_jobs():
            job_ref = row["job_ref"]
            card_ids = row.get("metadata", {}).get("card_ids", [])
            try:
                batch_job = self.client.batches.get(name=job_ref)
            except Exception as exc:
                log_progress(f"Stale check skipped {job_ref}: {exc}")
                continue
            state = batch_job.state.name if batch_job.state else "UNKNOWN"
            if state != "JOB_STATE_RUNNING":
                continue
            update_time = getattr(batch_job, "update_time", None)
            if not update_time:
                continue
            stale_min = (now - update_time).total_seconds() / 60
            if stale_min < BATCH_STALE_MINUTES:
                continue
            log_progress(
                f"Recovering stale batch {job_ref} (RUNNING, no update for {stale_min:.0f}m)"
            )
            try:
                self.client.batches.cancel(name=job_ref)
            except Exception as exc:
                log_progress(f"  Cancel failed (continuing): {exc}")
            self.store.log_job("gemini_batch", job_ref, "JOB_STATE_CANCELLED", {})
            reset = self.store.reset_cards_to_pending(card_ids)
            log_progress(f"  Reset {reset} cards for resubmit")
            recovered += 1
        return recovered

    def poll_batch(self, job_name: str, poll_interval: int | None = None) -> str:
        from datetime import datetime, timezone

        interval = poll_interval if poll_interval is not None else BATCH_POLL_INTERVAL
        while True:
            batch_job = self.client.batches.get(name=job_name)
            state = batch_job.state.name if batch_job.state else "UNKNOWN"
            log_progress(f"Batch {job_name}: {state}")
            if state in {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED"}:
                self.store.log_job("gemini_batch", job_name, state, {})
                return state
            update_time = getattr(batch_job, "update_time", None)
            if state == "JOB_STATE_RUNNING" and update_time:
                stale_min = (datetime.now(timezone.utc) - update_time).total_seconds() / 60
                if stale_min >= BATCH_STALE_MINUTES:
                    log_progress(
                        f"Batch {job_name} stale ({stale_min:.0f}m); cancelling for retry"
                    )
                    try:
                        self.client.batches.cancel(name=job_name)
                    except Exception as exc:
                        log_progress(f"  Cancel failed: {exc}")
                    self.store.log_job("gemini_batch", job_name, "JOB_STATE_CANCELLED", {})
                    return "JOB_STATE_CANCELLED"
            time.sleep(interval)

    def poll_batch_chunks(
        self,
        jobs: list[BatchChunkResult],
        poll_interval: int | None = None,
        parallel: bool = True,
    ) -> list[BatchChunkResult]:
        interval = poll_interval if poll_interval is not None else BATCH_POLL_INTERVAL

        def poll_one(job: BatchChunkResult) -> BatchChunkResult:
            state = self.poll_batch(job.job_name, poll_interval=interval)
            result = BatchChunkResult(
                job_name=job.job_name,
                card_ids=job.card_ids,
                jsonl_path=job.jsonl_path,
                state=state,
            )
            if state == "JOB_STATE_SUCCEEDED":
                result.parsed = self.parse_batch_results(job.job_name)
                print(f"Parsed {result.parsed} results from {job.job_name}")
            elif state in {"JOB_STATE_FAILED", "JOB_STATE_CANCELLED"}:
                reset = self.store.reset_cards_to_pending(job.card_ids)
                print(f"Reset {reset} cards after batch {state} for {job.job_name}")
            return result

        if not parallel or len(jobs) <= 1:
            return [poll_one(job) for job in jobs]

        workers = min(len(jobs), 8)
        updated: list[BatchChunkResult] = []
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(poll_one, job): job for job in jobs}
            for future in as_completed(futures):
                updated.append(future.result())
        return updated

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

    def parse_batch_chunks(self, jobs: list[BatchChunkResult]) -> int:
        total = 0
        for job in jobs:
            if job.state != "JOB_STATE_SUCCEEDED":
                print(f"Skipping parse for {job.job_name} (state={job.state})")
                continue
            parsed = self.parse_batch_results(job.job_name)
            job.parsed = parsed
            total += parsed
            print(f"Parsed {parsed} results from {job.job_name}")
        return total

    def run_batch_pipeline(
        self,
        limit: int | None = None,
        chunk_size: int | None = None,
        display_name: str = "pokemon-location-batch",
        poll_interval: int | None = None,
        max_in_flight: int = 3,
    ) -> dict:
        """Submit and poll incrementally so progress survives restarts."""
        from pokemon_card_localizer.pipeline.job_checkpoint import mark_phase_started

        mark_phase_started("annotate")
        all_jobs: list[dict] = []
        total_parsed = 0

        stale = self._recover_stale_batch_jobs()
        if stale:
            log_progress(f"Recovered {stale} stale batch job(s)")

        # Resume any in-flight Gemini jobs from prior runs.
        incomplete = self.store.get_incomplete_batch_jobs()
        if incomplete:
            log_progress(f"Resuming {len(incomplete)} in-flight batch jobs...")
            resume_jobs = [
                BatchChunkResult(
                    job_name=row["job_ref"],
                    card_ids=row["metadata"].get("card_ids", []),
                    jsonl_path=row["metadata"].get("jsonl_path", ""),
                    state=row["status"],
                )
                for row in incomplete
            ]
            completed = self.poll_batch_chunks(resume_jobs, poll_interval=poll_interval)
            chunk_parsed = sum(job.parsed for job in completed)
            total_parsed += chunk_parsed
            all_jobs.extend(
                {
                    "job_name": j.job_name,
                    "state": j.state,
                    "cards": len(j.card_ids),
                    "parsed": j.parsed,
                }
                for j in completed
            )
            log_progress(f"Resumed jobs parsed {chunk_parsed} cards (total {total_parsed})")

        size = chunk_size or BATCH_CHUNK_SIZE
        round_num = 0
        while True:
            pending_count = len(self.store.get_cards_pending_annotation())
            if pending_count == 0:
                break

            round_num += 1
            log_progress(
                f"Annotation round {round_num}: {pending_count} cards pending, "
                f"submitting up to {max_in_flight} chunks of {size}..."
            )
            submitted = self.submit_batch_chunks(
                chunk_size=size,
                display_name=f"{display_name}-r{round_num}",
                max_chunks=max_in_flight,
            )
            if not submitted:
                log_progress("No chunks submitted; stopping.")
                break

            completed = self.poll_batch_chunks(submitted, poll_interval=poll_interval)
            chunk_parsed = sum(job.parsed for job in completed)
            total_parsed += chunk_parsed
            all_jobs.extend(
                {
                    "job_name": j.job_name,
                    "state": j.state,
                    "cards": len(j.card_ids),
                    "parsed": j.parsed,
                }
                for j in completed
            )
            log_progress(
                f"Round {round_num} complete: parsed {chunk_parsed} this round, {total_parsed} total"
            )
            save_checkpoint(
                annotate_round=round_num,
                parsed_total=total_parsed,
                pending_remaining=len(self.store.get_cards_pending_annotation()),
            )

        return {
            "submitted": len(all_jobs),
            "parsed": total_parsed,
            "jobs": all_jobs,
        }
