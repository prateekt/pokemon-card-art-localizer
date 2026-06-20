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
        force: bool = False,
        download_images: bool = True,
    ) -> dict:
        if all_english:
            return self.ctx.catalog.ingest_all_english(
                download_images=download_images, force=force
            )
        if set_name:
            return self.ctx.catalog.ingest_set(
                set_name=set_name, download_images=download_images, force=force
            )
        raise ValueError("Specify --set or --all-english")

    def run_reference(self, force: bool = False) -> dict:
        pokedex_ids = []
        for card in self.ctx.store.get_cards():
            pokedex_ids.extend(card.national_pokedex_numbers)
        pokedex_ids = sorted(set(pokedex_ids))
        return self.ctx.reference.build_reference_data(pokedex_ids=pokedex_ids or None, force=force)

    def run_annotate_pilot(self, limit: int = 50) -> int:
        return self.ctx.vision.annotate_pilot(limit=limit)

    def run_batch_submit(self, limit: int | None = None) -> str:
        return self.ctx.vision.submit_batch(limit=limit)

    def run_batch_wait_and_parse(self, job_name: str) -> int:
        state = self.ctx.vision.poll_batch(job_name)
        if state != "JOB_STATE_SUCCEEDED":
            raise RuntimeError(f"Batch ended with state {state}")
        return self.ctx.vision.parse_batch_results(job_name)

    def run_merge(self) -> int:
        return self.ctx.merge.merge_all_from_vision()

    def run_export(self, fmt: str = "parquet") -> str:
        path = self.ctx.merge.export(fmt=fmt)
        return str(path)

    def status(self) -> dict:
        return {
            "total_cards": self.ctx.store.count_cards(),
            "by_status": self.ctx.store.count_by_status(),
        }
