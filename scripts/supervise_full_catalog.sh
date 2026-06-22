#!/usr/bin/env bash
# Supervise the full catalog job: restart on failure until complete.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export PYTHONPATH=src
export PYTHONUNBUFFERED=1

LOG="$ROOT/data/output/full_catalog_run.log"
PIDFILE="$ROOT/data/output/full_catalog.pid"
REPORT="$ROOT/data/output/full_catalog_report.json"
mkdir -p "$ROOT/data/output"

EXTRA_ARGS=()
if [[ -f "$ROOT/data/output/.ingest_complete" ]] || "$ROOT/.venv/bin/python3" -c "
import sqlite3
from pokemon_card_localizer.config import DB_PATH
c = sqlite3.connect(DB_PATH)
n = c.execute('SELECT COUNT(*) FROM sets WHERE ingest_complete=1').fetchone()[0]
raise SystemExit(0 if n >= 173 else 1)
" 2>/dev/null; then
  EXTRA_ARGS+=(--skip-ingest --skip-reference)
fi

if [[ -f "$REPORT" ]]; then
  echo "Catalog already complete: $REPORT"
  exit 0
fi

if [[ -f "$PIDFILE" ]]; then
  OLD_PID="$(cat "$PIDFILE")"
  if kill -0 "$OLD_PID" 2>/dev/null; then
    echo "Catalog job already running (pid $OLD_PID). Log: $LOG"
    exit 0
  fi
  rm -f "$PIDFILE"
fi

echo "Starting supervised catalog run at $(date -u +%Y-%m-%dT%H:%M:%SZ)" | tee -a "$LOG"
echo "Extra args: ${EXTRA_ARGS[*]:-(none)}" | tee -a "$LOG"

attempt=0
while [[ ! -f "$REPORT" ]]; do
  attempt=$((attempt + 1))
  echo "--- attempt $attempt at $(date -u +%Y-%m-%dT%H:%M:%SZ) ---" | tee -a "$LOG"
  if command -v setsid >/dev/null 2>&1; then
    setsid "$ROOT/.venv/bin/python3" "$ROOT/scripts/run_full_catalog.py" --resume "${EXTRA_ARGS[@]}" >>"$LOG" 2>&1
  else
    "$ROOT/.venv/bin/python3" "$ROOT/scripts/run_full_catalog.py" --resume "${EXTRA_ARGS[@]}" >>"$LOG" 2>&1
  fi
  status=$?
  if [[ $status -eq 0 ]]; then
    break
  fi
  echo "Run exited with error (code $status); retrying in 60s..." | tee -a "$LOG"
  sleep 60
done

echo "Catalog complete at $(date -u +%Y-%m-%dT%H:%M:%SZ)" | tee -a "$LOG"
echo "CSV: $ROOT/data/output/pokemon_card_locations.csv"
