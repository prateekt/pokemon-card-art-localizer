#!/usr/bin/env bash
# Interactive live dashboard — run this in your Cursor terminal tab.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH=src

REFRESH="${WATCH_REFRESH_SEC:-30}"

while [[ ! -f data/output/full_catalog_report.json ]]; do
  clear 2>/dev/null || printf '\n%.0s' {1..3}
  echo "╔══════════════════════════════════════════════════════════════╗"
  echo "║        Pokémon Card Catalog — Live Annotation Progress       ║"
  echo "╚══════════════════════════════════════════════════════════════╝"
  echo "  $(date -u '+%Y-%m-%d %H:%M:%S UTC')   (refresh every ${REFRESH}s — Ctrl+C to stop watching)"
  echo ""
  .venv/bin/python3 - <<'PY'
import sqlite3
from pokemon_card_localizer.config import DB_PATH, OUTPUT_DIR
from pokemon_card_localizer.sources.catalog_store import CatalogStore
from pathlib import Path
import subprocess

store = CatalogStore()
conn = sqlite3.connect(DB_PATH)
vision = conn.execute('SELECT COUNT(*) FROM vision_results WHERE status="done"').fetchone()[0]
total = store.count_cards()
pending = len(store.get_cards_pending_annotation())
inflight = len(store.get_incomplete_batch_jobs())
merged = conn.execute("SELECT COUNT(*) FROM merged_annotations").fetchone()[0]
running = subprocess.run(["pgrep","-f","run_full_catalog.py"], capture_output=True).returncode == 0
pct = 100 * vision / max(total, 1)
filled = int(40 * pct / 100)
bar = "█" * filled + "░" * (40 - filled)
eta_h = (pending / 600) * 20 / 60
print(f"  Annotated   {vision:,} / {total:,}  ({pct:.1f}%)")
print(f"  [{bar}]")
print(f"  Pending     {pending:,} cards")
print(f"  In flight   {inflight} Gemini batch jobs")
print(f"  Merged CSV  {merged:,} rows (final export at end)")
print(f"  Pipeline    {'RUNNING' if running else 'STOPPED'}")
print(f"  ETA         ~{eta_h:.1f}h" if eta_h >= 1 else f"  ETA         ~{int(eta_h*60)}m")
PY
  echo ""
  echo "  Recent log:"
  tail -8 data/output/full_catalog_run.log 2>/dev/null | sed 's/^/    /'
  echo ""
  echo "  (Pipeline keeps running if you stop watching)"
  sleep "$REFRESH"
done
clear 2>/dev/null || true
echo "✅ Catalog complete!  →  data/output/pokemon_card_locations.csv"
