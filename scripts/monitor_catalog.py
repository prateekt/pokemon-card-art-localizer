#!/usr/bin/env python3
"""Monitor catalog pipeline until full_catalog_report.json exists."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pokemon_card_localizer.config import DB_PATH, OUTPUT_DIR  # noqa: E402
from pokemon_card_localizer.sources.catalog_store import CatalogStore  # noqa: E402

STATUS_PATH = OUTPUT_DIR / "catalog_monitor_status.json"
REPORT_PATH = OUTPUT_DIR / "full_catalog_report.json"
PID_PATH = OUTPUT_DIR / "full_catalog.pid"
LOG_PATH = OUTPUT_DIR / "full_catalog_run.log"
SUPERVISOR = ROOT / "scripts" / "supervise_full_catalog.sh"
POLL_SEC = 300  # 5 minutes


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_status(**fields) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"updated_at": _now(), **fields}
    STATUS_PATH.write_text(json.dumps(payload, indent=2, default=str))


def _job_running() -> bool:
    if PID_PATH.exists():
        try:
            pid = int(PID_PATH.read_text().strip())
            os.kill(pid, 0)
            return True
        except (OSError, ValueError):
            pass
    # fallback: pgrep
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


def _start_supervisor() -> None:
    subprocess.Popen(
        ["/bin/bash", str(SUPERVISOR)],
        cwd=ROOT,
        stdout=open(OUTPUT_DIR / "supervisor.log", "a"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def _snapshot() -> dict:
    import sqlite3

    store = CatalogStore()
    conn = sqlite3.connect(DB_PATH)
    vision = conn.execute(
        'SELECT COUNT(*) FROM vision_results WHERE status="done"'
    ).fetchone()[0]
    pending = len(store.get_cards_pending_annotation())
    incomplete = len(store.get_incomplete_batch_jobs())
    merged = conn.execute("SELECT COUNT(*) FROM merged_annotations").fetchone()[0]
    csv_path = OUTPUT_DIR / "pokemon_card_locations.csv"
    csv_rows = 0
    if csv_path.exists():
        try:
            csv_rows = max(0, sum(1 for _ in csv_path.open()) - 1)
        except OSError:
            pass
    log_tail = ""
    if LOG_PATH.exists():
        lines = LOG_PATH.read_text(errors="replace").splitlines()
        log_tail = "\n".join(lines[-5:])
    return {
        "vision_done": vision,
        "total_cards": store.count_cards(),
        "pending": pending,
        "incomplete_batch_jobs": incomplete,
        "merged": merged,
        "csv_rows": csv_rows,
        "report_exists": REPORT_PATH.exists(),
        "job_running": _job_running(),
        "log_tail": log_tail,
    }


def main() -> None:
    print(f"Monitor started; polling every {POLL_SEC}s", flush=True)
    restarts = 0
    while not REPORT_PATH.exists():
        try:
            snap = _snapshot()
            snap["restarts"] = restarts
            _write_status(**snap)
            pct = round(100 * snap["vision_done"] / max(snap["total_cards"], 1), 1)
            print(
                f"[{_now()}] {snap['vision_done']}/{snap['total_cards']} ({pct}%) "
                f"pending={snap['pending']} running={snap['job_running']}",
                flush=True,
            )
            if not snap["job_running"]:
                print("Job not running — starting supervisor...", flush=True)
                _start_supervisor()
                restarts += 1
                time.sleep(15)
                continue
        except Exception as exc:
            print(f"Monitor error: {exc}", flush=True)
            _write_status(error=str(exc), restarts=restarts)
        time.sleep(POLL_SEC)

    final = _snapshot()
    final["restarts"] = restarts
    final["complete"] = True
    _write_status(**final)
    print(f"Catalog complete. CSV rows: {final['csv_rows']}", flush=True)


if __name__ == "__main__":
    main()
