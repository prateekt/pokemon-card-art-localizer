#!/usr/bin/env bash
# Append human-readable progress lines every 5 minutes.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH=src
LOG="$ROOT/data/output/progress_every_5min.log"
mkdir -p "$ROOT/data/output"

while true; do
  LINE="$(PYTHONPATH=src "$ROOT/.venv/bin/python3" - <<'PY'
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from pokemon_card_localizer.config import DB_PATH, OUTPUT_DIR
from pokemon_card_localizer.sources.catalog_store import CatalogStore

c = sqlite3.connect(DB_PATH)
s = CatalogStore()
vd = c.execute('SELECT COUNT(*) FROM vision_results WHERE status="done"').fetchone()[0]
total = s.count_cards()
pending = len(s.get_cards_pending_annotation())
inflight = len(s.get_incomplete_batch_jobs())
done = (OUTPUT_DIR / "full_catalog_report.json").exists()
running = bool(__import__("subprocess").run(
    ["pgrep", "-f", "run_full_catalog.py"], capture_output=True, text=True
).stdout.strip())
ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
pct = 100 * vd / max(total, 1)
print(f"{ts} | {vd}/{total} ({pct:.1f}%) | pending={pending} | inflight={inflight} | running={running} | complete={done}")
PY
)"
  echo "$LINE" | tee -a "$LOG"
  if echo "$LINE" | grep -q "complete=True"; then
    echo "Catalog complete — stopping 5min progress log." | tee -a "$LOG"
    break
  fi
  sleep 300
done
