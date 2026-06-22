#!/usr/bin/env python3
"""Run a production benchmark across the first N Pokemon TCG sets with resource metrics."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

from pokemon_card_localizer.config import OUTPUT_DIR, POKEMONTCG_IO_API_KEY, ensure_data_dirs
from pokemon_card_localizer.pipeline.benchmark import (
    ResourceMonitor,
    accuracy_report,
    disk_snapshot,
    extrapolate_full_catalog,
    production_readiness,
)
from pokemon_card_localizer.pipeline.orchestrator import JobContext, Orchestrator
from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache
from pokemon_card_localizer.sources.ptcgsdk import get_first_n_set_names, init_api


def _build_orchestrator() -> tuple[Orchestrator, any]:
    from pokemon_card_localizer.agents.catalog_agent import CatalogAgent
    from pokemon_card_localizer.agents.merge_agent import MergeAgent
    from pokemon_card_localizer.agents.reference_agent import ReferenceAgent
    from pokemon_card_localizer.agents.vision_agent import VisionAgent
    from pokemon_card_localizer.sources.catalog_store import CatalogStore

    store = CatalogStore()
    pokeapi = PokeAPICache()
    reference = ReferenceAgent(cache=pokeapi)
    ctx = JobContext(
        store=store,
        pokeapi=pokeapi,
        reference=reference,
        catalog=CatalogAgent(store=store),
        vision=VisionAgent(store=store, reference_agent=reference),
        merge=MergeAgent(store=store, pokeapi=pokeapi),
    )
    return Orchestrator(ctx), store


def run_benchmark(
    first_n: int = 80,
    skip_ingest: bool = False,
    skip_reference: bool = False,
    reannotate: bool = False,
    chunk_size: int | None = None,
) -> dict:
    ensure_data_dirs()
    init_api(POKEMONTCG_IO_API_KEY)
    set_names = get_first_n_set_names(first_n)
    orch, store = _build_orchestrator()

    monitor = ResourceMonitor(interval_sec=10.0)
    monitor.start()
    wall_t0 = time.perf_counter()
    timings: dict[str, float] = {}
    report: dict = {
        "benchmark": "production",
        "first_n_sets": first_n,
        "set_names": set_names,
        "disk_before_mb": disk_snapshot(),
    }

    if reannotate:
        cleared = store.clear_annotations_for_reannotation(set_names=set_names)
        report["reannotate"] = {"cleared_cards": cleared}

    if skip_ingest:
        report["ingest"] = {"skipped": True}
        timings["ingest_sec"] = 0.0
    else:
        t0 = time.perf_counter()
        report["ingest"] = orch.run_ingest(first_n=first_n)
        timings["ingest_sec"] = round(time.perf_counter() - t0, 1)

    pending = len(store.get_cards_pending_annotation())
    report["pending_annotation"] = pending

    if skip_reference:
        report["reference"] = {"skipped": True}
        timings["reference_sec"] = 0.0
    else:
        t0 = time.perf_counter()
        report["reference"] = orch.run_reference(force=False)
        timings["reference_sec"] = round(time.perf_counter() - t0, 1)

    t0 = time.perf_counter()
    if pending > 0:
        kwargs = {}
        if chunk_size is not None:
            kwargs["chunk_size"] = chunk_size
        result = orch.run_batch_pipeline(limit=None, **kwargs)
        report["batch"] = result
        report["annotation_mode"] = "batch_chunked_parallel"
    else:
        report["annotation_mode"] = "skipped_existing"
    timings["annotate_sec"] = round(time.perf_counter() - t0, 1)

    t0 = time.perf_counter()
    report["merged"] = orch.run_merge()
    timings["merge_sec"] = round(time.perf_counter() - t0, 1)

    t0 = time.perf_counter()
    export_path = orch.run_export()
    timings["export_sec"] = round(time.perf_counter() - t0, 1)
    report["export_path"] = export_path

    df = pd.read_parquet(Path(export_path))
    if "set_name" not in df.columns:
        cards = {c.id: c for c in store.get_cards()}
        df["set_name"] = df["card_id"].map(lambda cid: cards.get(cid, None) and cards[cid].set_name)

    map_path = OUTPUT_DIR / "map_ready.parquet"
    if map_path.exists():
        map_df = pd.read_parquet(map_path)
        df = df.merge(
            map_df[["card_id", "latitude", "longitude", "geocode_source"]],
            on="card_id",
            how="left",
        )

    accuracy = accuracy_report(df, set_names)
    report["accuracy"] = accuracy
    report["timings_sec"] = timings
    report["timings_sec"]["total_sec"] = round(time.perf_counter() - wall_t0, 1)
    report["timings_sec"]["wall_clock_sec"] = report["timings_sec"]["total_sec"]
    report["status"] = orch.status()
    report["disk_after_mb"] = disk_snapshot()
    report["resources"] = monitor.stop()
    report["production_readiness"] = production_readiness(
        accuracy,
        timings,
        report.get("ingest", {}),
        accuracy.get("cards_total", 0),
    )
    report["full_catalog_extrapolation"] = extrapolate_full_catalog(
        benchmark_cards=accuracy.get("cards_total", 0),
        benchmark_timings=timings,
    )

    out = OUTPUT_DIR / "benchmark_report.json"
    out.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report, indent=2, default=str))
    print(f"\nFull report: {out}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Production benchmark for Pokemon Card Localizer")
    parser.add_argument("first_n", nargs="?", type=int, default=80, help="Number of sets (default 80)")
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--skip-reference", action="store_true")
    parser.add_argument("--reannotate", action="store_true", help="Clear and re-annotate scoped sets")
    parser.add_argument("--chunk-size", type=int, default=None)
    args = parser.parse_args()

    run_benchmark(
        first_n=args.first_n,
        skip_ingest=args.skip_ingest,
        skip_reference=args.skip_reference,
        reannotate=args.reannotate,
        chunk_size=args.chunk_size,
    )


if __name__ == "__main__":
    main()
