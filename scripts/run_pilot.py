#!/usr/bin/env python3
"""Run a timed pilot across the first N Pokemon TCG sets and summarize accuracy."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd

from pokemon_card_localizer.config import OUTPUT_DIR, ensure_data_dirs
from pokemon_card_localizer.pipeline.orchestrator import JobContext, Orchestrator
from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache
from pokemon_card_localizer.sources.ptcgsdk import get_first_n_set_names, init_api
from pokemon_card_localizer.config import POKEMONTCG_IO_API_KEY


def _accuracy_report(df: pd.DataFrame, set_names: list[str]) -> dict:
    if df.empty:
        return {"error": "no merged annotations"}

    pilot = df[df["set_name"].isin(set_names)] if "set_name" in df.columns else df
    locatable = pilot[~pilot["is_abstract_background"].fillna(False)]
    mappable = pilot[pilot["is_mappable"] == True]  # noqa: E712

    conf = pilot["confidence"].astype(float)
    gc = pilot.get("game_comparison_alignment", pd.Series(dtype=str))

    return {
        "cards_total": int(len(pilot)),
        "abstract_or_studio": int(pilot["is_abstract_background"].fillna(False).sum()),
        "locatable": int(len(locatable)),
        "mappable": int(len(mappable)),
        "mappable_named": int((mappable["map_location_type"] == "named").sum())
        if "map_location_type" in mappable.columns
        else 0,
        "mappable_generic": int((mappable["map_location_type"] == "generic").sum())
        if "map_location_type" in mappable.columns
        else 0,
        "needs_review_status": int((pilot.get("status", pd.Series()) == "needs_review").sum())
        if "status" in pilot.columns
        else None,
        "confidence_mean": round(float(conf.mean()), 3),
        "confidence_median": round(float(conf.median()), 3),
        "confidence_lt_0_5": int((conf < 0.5).sum()),
        "game_aligned": int((gc == "aligned").sum()),
        "game_partial": int((gc == "partial").sum()),
        "game_not_applicable": int((gc == "not_applicable").sum()),
        "merge_corrections": int(pilot["merge_corrections"].notna().sum())
        if "merge_corrections" in pilot.columns
        else 0,
        "by_set": pilot.groupby("set_name").agg(
            cards=("card_id", "count"),
            mappable=("is_mappable", "sum"),
            mean_confidence=("confidence", "mean"),
        ).round(3).to_dict("index")
        if "set_name" in pilot.columns
        else {},
    }


def main(first_n: int = 10, use_batch: bool = True, skip_ingest: bool = False, skip_reference: bool = False, reannotate: bool = False) -> None:
    ensure_data_dirs()
    init_api(POKEMONTCG_IO_API_KEY)
    set_names = get_first_n_set_names(first_n)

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
    orch = Orchestrator(ctx)

    if reannotate:
        cleared = store.clear_annotations_for_reannotation(set_names=set_names)
        report_reannotate = {"cleared_cards": cleared, "set_names": set_names}
    else:
        report_reannotate = None

    timings: dict[str, float] = {}
    report: dict = {"first_n_sets": first_n, "set_names": set_names}
    if report_reannotate:
        report["reannotate"] = report_reannotate

    if skip_ingest:
        report["ingest"] = {"skipped": True}
        timings["ingest_sec"] = 0.0
    else:
        t0 = time.perf_counter()
        report["ingest"] = orch.run_ingest(first_n=first_n)
        timings["ingest_sec"] = round(time.perf_counter() - t0, 1)

    pending = len(store.get_cards_pending_annotation())
    report["pending_annotation"] = pending

    t0 = time.perf_counter()
    if skip_reference:
        report["reference"] = {"skipped": True}
        timings["reference_sec"] = 0.0
    else:
        report["reference"] = orch.run_reference(force=False)
        timings["reference_sec"] = round(time.perf_counter() - t0, 1)

    t0 = time.perf_counter()
    if pending > 0:
        if use_batch:
            result = orch.run_batch_pipeline()
            report["batch"] = result
            report["annotation_mode"] = "batch_chunked"
        else:
            annotated = orch.run_annotate_pilot(limit=pending)
            report["annotation_mode"] = "pilot"
            report["annotated"] = annotated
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

    report["accuracy"] = _accuracy_report(df, set_names)
    report["timings_sec"] = timings
    report["timings_sec"]["total_sec"] = round(sum(timings.values()), 1)
    report["status"] = orch.status()

    out = OUTPUT_DIR / "pilot_report.json"
    out.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report, indent=2, default=str))
    print(f"\nFull report: {out}")


if __name__ == "__main__":
    import sys

    n = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 10
    batch = "--pilot" not in sys.argv
    skip_ingest = "--skip-ingest" in sys.argv
    skip_reference = "--skip-reference" in sys.argv
    reannotate = "--reannotate" in sys.argv
    main(first_n=n, use_batch=batch, skip_ingest=skip_ingest, skip_reference=skip_reference, reannotate=reannotate)
