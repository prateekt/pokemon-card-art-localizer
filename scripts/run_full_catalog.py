#!/usr/bin/env python3
"""Run the full English Pokemon TCG catalog pipeline (append to existing work)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import traceback
from pathlib import Path

# Line-buffer stdout for long-running jobs (ingest + batch annotate).
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

from pokemon_card_localizer.config import OUTPUT_DIR, POKEMONTCG_IO_API_KEY, ensure_data_dirs
from pokemon_card_localizer.pipeline.job_checkpoint import (
    load_checkpoint,
    log_progress,
    mark_phase_complete,
    mark_phase_started,
    save_checkpoint,
)
from pokemon_card_localizer.pipeline.orchestrator import JobContext, Orchestrator
from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache
from pokemon_card_localizer.sources.ptcgsdk import init_api

PHASES = ("ingest", "reference", "annotate", "merge", "export")
PID_PATH = OUTPUT_DIR / "full_catalog.pid"
REPORT_PATH = OUTPUT_DIR / "full_catalog_report.json"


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


def _write_pid() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    PID_PATH.write_text(str(os.getpid()))


def _clear_pid() -> None:
    if PID_PATH.exists():
        PID_PATH.unlink(missing_ok=True)


def _phase_index(name: str) -> int:
    return PHASES.index(name)


def _should_run(phase: str, resume: bool, start_phase: str | None) -> bool:
    if start_phase and _phase_index(phase) < _phase_index(start_phase):
        return False
    if not resume:
        return True
    checkpoint = load_checkpoint()
    last = checkpoint.get("last_completed_phase")
    if not last or last not in PHASES:
        return True
    return _phase_index(phase) > _phase_index(last)


def run_full_catalog(
    skip_ingest: bool = False,
    skip_reference: bool = False,
    skip_annotate: bool = False,
    chunk_size: int | None = None,
    resume: bool = False,
    phase: str | None = None,
) -> dict:
    ensure_data_dirs()
    if not POKEMONTCG_IO_API_KEY:
        raise SystemExit("POKEMONTCG_IO_API_KEY is required")

    if REPORT_PATH.exists() and resume and phase is None:
        log_progress(f"Catalog already complete: {REPORT_PATH}")
        return json.loads(REPORT_PATH.read_text())

    init_api(POKEMONTCG_IO_API_KEY)
    orch, store = _build_orchestrator()
    report: dict = {"timings_sec": {}, "status_before": orch.status(), "resume": resume}
    t_start = time.perf_counter()

    def _run_phase(name: str) -> bool:
        if phase and name != phase:
            return False
        if skip_ingest and name == "ingest":
            return False
        if skip_reference and name == "reference":
            return False
        if skip_annotate and name == "annotate":
            return False
        return _should_run(name, resume=resume, start_phase=phase)

    if _run_phase("ingest"):
        mark_phase_started("ingest")
        t0 = time.perf_counter()
        ingest = orch.run_ingest(all_english=True)
        report["ingest"] = ingest
        report["timings_sec"]["ingest"] = round(time.perf_counter() - t0, 1)
        mark_phase_complete("ingest", ingest_summary=ingest)
        log_progress(f"Ingest complete: {ingest}")

    report["status_after_ingest"] = orch.status()

    if _run_phase("reference"):
        mark_phase_started("reference")
        t0 = time.perf_counter()
        report["reference"] = orch.run_reference()
        report["timings_sec"]["reference"] = round(time.perf_counter() - t0, 1)
        mark_phase_complete("reference")
        log_progress("Reference build complete")

    pending = len(store.get_cards_pending_annotation())
    report["pending_annotation"] = pending

    if _run_phase("annotate"):
        if pending > 0:
            mark_phase_started("annotate", pending=pending)
            t0 = time.perf_counter()
            report["batch"] = orch.run_batch_pipeline(chunk_size=chunk_size)
            report["timings_sec"]["annotate"] = round(time.perf_counter() - t0, 1)
            mark_phase_complete("annotate", batch_summary=report["batch"])
            log_progress(f"Batch annotation complete: {report['batch']}")
        else:
            report["batch"] = {"skipped": True, "reason": "no pending cards"}
            mark_phase_complete("annotate", batch_summary=report["batch"])
    elif skip_annotate:
        report["batch"] = {"skipped": True}
    else:
        report["batch"] = report.get("batch", {"skipped": True, "reason": "phase skipped"})

    if _run_phase("merge"):
        mark_phase_started("merge")
        t0 = time.perf_counter()
        report["merged"] = orch.run_merge()
        report["timings_sec"]["merge"] = round(time.perf_counter() - t0, 1)
        mark_phase_complete("merge", merged=report["merged"])
        log_progress(f"Merge complete: {report['merged']} annotations")

    if _run_phase("export"):
        mark_phase_started("export")
        t0 = time.perf_counter()
        export_path = orch.run_export()
        report["export_path"] = export_path
        report["csv_path"] = str(OUTPUT_DIR / "pokemon_card_locations.csv")
        report["timings_sec"]["export"] = round(time.perf_counter() - t0, 1)
        mark_phase_complete("export")
        log_progress(f"Export complete: {export_path}")

    report["status_after"] = orch.status()
    report["timings_sec"]["total"] = round(time.perf_counter() - t_start, 1)

    REPORT_PATH.write_text(json.dumps(report, indent=2, default=str))
    save_checkpoint(last_completed_phase="export", phase="done")
    log_progress(json.dumps(report, indent=2, default=str))
    log_progress(f"\nReport: {REPORT_PATH}")
    log_progress(f"Catalog CSV: {OUTPUT_DIR / 'pokemon_card_locations.csv'}")
    return report


def _handle_signal(signum, _frame) -> None:
    log_progress(f"\nReceived signal {signum}; saving checkpoint and exiting.")
    save_checkpoint(interrupted=True, signal=signum)
    _clear_pid()
    raise SystemExit(128 + signum)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-ingest", action="store_true")
    parser.add_argument("--skip-reference", action="store_true")
    parser.add_argument("--skip-annotate", action="store_true", help="Merge/export only")
    parser.add_argument("--chunk-size", type=int, default=None)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip phases already marked complete in catalog_checkpoint.json",
    )
    parser.add_argument(
        "--phase",
        choices=PHASES,
        default=None,
        help="Run a single phase only",
    )
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    _write_pid()
    try:
        run_full_catalog(
            skip_ingest=args.skip_ingest,
            skip_reference=args.skip_reference,
            skip_annotate=args.skip_annotate,
            chunk_size=args.chunk_size,
            resume=args.resume or bool(args.phase),
            phase=args.phase,
        )
    except Exception:
        traceback.print_exc()
        save_checkpoint(fatal_error=traceback.format_exc())
        raise
    finally:
        _clear_pid()


if __name__ == "__main__":
    main()
