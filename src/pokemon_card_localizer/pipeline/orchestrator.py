from __future__ import annotations

from dataclasses import dataclass, field

from pokemon_card_localizer.agents.catalog_agent import CatalogAgent
from pokemon_card_localizer.agents.merge_agent import MergeAgent
from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
from pokemon_card_localizer.agents.vision_agent import VisionAgent
from pokemon_card_localizer.sources.catalog_store import CatalogStore
from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache


@dataclass
class JobContext:
    store: CatalogStore = field(default_factory=CatalogStore)
    pokeapi: PokeAPICache = field(default_factory=PokeAPICache)
    reference: ReferenceAgent = field(default_factory=ReferenceAgent)
    catalog: CatalogAgent = field(default_factory=CatalogAgent)
    vision: VisionAgent = field(default_factory=VisionAgent)
    merge: MergeAgent = field(default_factory=MergeAgent)


class Orchestrator:
    def __init__(self, ctx: JobContext | None = None) -> None:
        self.ctx = ctx or JobContext()

    def run_ingest(
        self,
        set_name: str | None = None,
        all_english: bool = False,
        first_n: int | None = None,
        force: bool = False,
        download_images: bool = True,
    ) -> dict:
        if first_n is not None:
            return self.ctx.catalog.ingest_first_n_sets(
                n=first_n,
                download_images=download_images,
                force=force,
            )
        if all_english:
            return self.ctx.catalog.ingest_all_english(
                download_images=download_images, force=force
            )
        if set_name:
            return self.ctx.catalog.ingest_set(
                set_name=set_name, download_images=download_images, force=force
            )
        raise ValueError("Specify --set, --first, or --all-english")

    def run_reference(self, force: bool = False) -> dict:
        pokedex_ids = []
        for card in self.ctx.store.get_cards():
            pokedex_ids.extend(card.national_pokedex_numbers)
        pokedex_ids = sorted(set(pokedex_ids))
        return self.ctx.reference.build_reference_data(pokedex_ids=pokedex_ids or None, force=force)

    def run_annotate_pilot(self, limit: int = 50) -> int:
        return self.ctx.vision.annotate_pilot(limit=limit)

    def run_batch_submit(
        self,
        limit: int | None = None,
        chunk_size: int | None = None,
    ) -> list[str]:
        jobs = self.ctx.vision.submit_batch_chunks(limit=limit, chunk_size=chunk_size)
        return [job.job_name for job in jobs]

    def run_batch_wait_and_parse(
        self,
        job_names: list[str] | str,
        chunk_size: int | None = None,
    ) -> int:
        from pokemon_card_localizer.agents.vision_agent import BatchChunkResult

        if isinstance(job_names, str):
            job_names = [job_names]
        jobs = [
            BatchChunkResult(job_name=name, card_ids=[], jsonl_path="", state="JOB_STATE_PENDING")
            for name in job_names
        ]
        completed = self.ctx.vision.poll_batch_chunks(jobs)
        return self.ctx.vision.parse_batch_chunks(completed)

    def run_batch_pipeline(
        self,
        limit: int | None = None,
        chunk_size: int | None = None,
    ) -> dict:
        return self.ctx.vision.run_batch_pipeline(limit=limit, chunk_size=chunk_size)

    def run_batch_resume(self) -> dict:
        """Poll and parse any batch jobs still marked in-flight in job_runs."""
        from pokemon_card_localizer.agents.vision_agent import BatchChunkResult

        pending_jobs = self.ctx.store.get_incomplete_batch_jobs()
        if not pending_jobs:
            return {"resumed": 0, "parsed": 0}

        jobs = [
            BatchChunkResult(
                job_name=row["job_ref"],
                card_ids=row["metadata"].get("card_ids", []),
                jsonl_path=row["metadata"].get("jsonl_path", ""),
                state=row["status"],
            )
            for row in pending_jobs
        ]
        completed = self.ctx.vision.poll_batch_chunks(jobs)
        parsed = self.ctx.vision.parse_batch_chunks(completed)
        return {"resumed": len(jobs), "parsed": parsed, "jobs": [j.job_name for j in completed]}

    def run_merge(self) -> int:
        return self.ctx.merge.merge_all_from_vision()

    def run_export(self, fmt: str = "parquet") -> str:
        path = self.ctx.merge.export(fmt=fmt)
        return str(path)

    def status(self) -> dict:
        pending = len(self.ctx.store.get_cards_pending_annotation())
        return {
            "total_cards": self.ctx.store.count_cards(),
            "pending_annotation": pending,
            "by_status": self.ctx.store.count_by_status(),
        }
