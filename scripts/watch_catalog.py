#!/usr/bin/env python3
"""Interactive catalog progress dashboard — refreshes in-place in the terminal."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pokemon_card_localizer.config import DB_PATH, OUTPUT_DIR  # noqa: E402
from pokemon_card_localizer.sources.catalog_store import CatalogStore  # noqa: E402

REFRESH_SEC = int(os.getenv("WATCH_REFRESH_SEC", "30"))
SUMMARY_EVERY_SEC = int(os.getenv("WATCH_SUMMARY_EVERY_SEC", "300"))
LOG_PATH = OUTPUT_DIR / "full_catalog_run.log"
REPORT_PATH = OUTPUT_DIR / "full_catalog_report.json"


def _clear() -> None:
    sys.stdout.write("\033[2J\033[H")
    sys.stdout.flush()


def _job_running() -> bool:
    try:
        out = subprocess.run(
            ["pgrep", "-f", "run_full_catalog.py"],
            capture_output=True,
            text=True,
            check=False,
        )
        return bool(out.stdout.strip())
    except Exception:
        return False


def _snapshot() -> dict:
    store = CatalogStore()
    conn = sqlite3.connect(DB_PATH)
    vision = conn.execute(
        'SELECT COUNT(*) FROM vision_results WHERE status="done"'
    ).fetchone()[0]
    total = store.count_cards()
    pending = len(store.get_cards_pending_annotation())
    inflight = len(store.get_incomplete_batch_jobs())
    merged = conn.execute("SELECT COUNT(*) FROM merged_annotations").fetchone()[0]
    return {
        "vision": vision,
        "total": total,
        "pending": pending,
        "inflight": inflight,
        "merged": merged,
        "complete": REPORT_PATH.exists(),
        "running": _job_running(),
    }


def _log_tail(n: int = 8) -> list[str]:
    if not LOG_PATH.exists():
        return ["(no log yet)"]
    lines = LOG_PATH.read_text(errors="replace").splitlines()
    return lines[-n:] if lines else ["(empty log)"]


def _bar(pct: float, width: int = 40) -> str:
    filled = int(width * pct / 100)
    return "█" * filled + "░" * (width - filled)


def _eta_minutes(pending: int) -> str:
    # ~600 cards / ~20 min per round (3 chunks × 200)
    if pending <= 0:
        return "0m"
    rounds = pending / 600
    mins = rounds * 20
    if mins < 60:
        return f"~{int(mins)}m"
    return f"~{mins / 60:.1f}h"


def _render(snap: dict, tick: int, started: float) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    pct = 100 * snap["vision"] / max(snap["total"], 1)
    elapsed = int(time.time() - started)
    next_summary = SUMMARY_EVERY_SEC - (elapsed % SUMMARY_EVERY_SEC)

    _clear()
    print("╔══════════════════════════════════════════════════════════════╗")
    print("║        Pokémon Card Catalog — Live Annotation Progress       ║")
    print("╚══════════════════════════════════════════════════════════════╝")
    print(f"  {now}   refresh every {REFRESH_SEC}s   next summary in {next_summary}s")
    print()
    print(f"  Annotation  {snap['vision']:,} / {snap['total']:,}  ({pct:.1f}%)")
    print(f"  [{_bar(pct)}]")
    print()
    print(f"  Pending       {snap['pending']:,} cards")
    print(f"  Batch jobs    {snap['inflight']} in flight on Gemini")
    print(f"  Merged (CSV)  {snap['merged']:,} rows (updates at end)")
    print(f"  Pipeline      {'🟢 RUNNING' if snap['running'] else '🔴 STOPPED'}")
    print(f"  Complete      {'✅ YES' if snap['complete'] else '⏳ No'}")
    print(f"  ETA           {_eta_minutes(snap['pending'])}")
    print()
    if tick > 0 and elapsed % SUMMARY_EVERY_SEC < REFRESH_SEC:
        print("  ── 5-minute summary ──")
        print(f"  Progress since start: tick #{tick}")
        print()
    print("  Recent log:")
    for line in _log_tail(10):
        print(f"    {line[:100]}")
    print()
    print("  Press Ctrl+C to stop watching (pipeline keeps running in background)")
    sys.stdout.flush()


def main() -> None:
    if not sys.stdout.isatty():
        # Non-TTY fallback: one line per refresh
        while not REPORT_PATH.exists():
            snap = _snapshot()
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            pct = 100 * snap["vision"] / max(snap["total"], 1)
            print(
                f"{now} | {snap['vision']}/{snap['total']} ({pct:.1f}%) | "
                f"pending={snap['pending']} | inflight={snap['inflight']} | "
                f"running={snap['running']} | complete={snap['complete']} | "
                f"eta={_eta_minutes(snap['pending'])}",
                flush=True,
            )
            time.sleep(REFRESH_SEC)
        return

    started = time.time()
    tick = 0
    try:
        while not REPORT_PATH.exists():
            snap = _snapshot()
            _render(snap, tick, started)
            tick += 1
            time.sleep(REFRESH_SEC)
        snap = _snapshot()
        _render(snap, tick, started)
        print("\n  ✅ Catalog complete! See data/output/pokemon_card_locations.csv")
    except KeyboardInterrupt:
        print("\n\n  Stopped watching. Pipeline continues in background.")
        print("  Restart watch:  PYTHONPATH=src .venv/bin/python3 scripts/watch_catalog.py")


if __name__ == "__main__":
    main()
