from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pokemon_card_localizer.config import OUTPUT_DIR

CHECKPOINT_PATH = OUTPUT_DIR / "catalog_checkpoint.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_checkpoint() -> dict[str, Any]:
    if not CHECKPOINT_PATH.exists():
        return {"phase": "ingest", "updated_at": None, "history": []}
    return json.loads(CHECKPOINT_PATH.read_text())


def save_checkpoint(**fields: Any) -> dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    state = load_checkpoint()
    state.update(fields)
    state["updated_at"] = _now()
    history = state.setdefault("history", [])
    event = {k: v for k, v in fields.items() if k != "history"}
    if event:
        history.append({"at": state["updated_at"], **event})
        state["history"] = history[-200:]
    CHECKPOINT_PATH.write_text(json.dumps(state, indent=2, default=str))
    return state


def log_progress(message: str) -> None:
    """Print with flush so nohup/tee logs stay current."""
    print(message, flush=True)
    sys.stdout.flush()


def mark_phase_complete(phase: str, **extra: Any) -> None:
    save_checkpoint(phase=phase, last_completed_phase=phase, **extra)


def mark_phase_started(phase: str, **extra: Any) -> None:
    save_checkpoint(current_phase=phase, phase_started_at=_now(), **extra)


def mark_set_done(set_name: str, idx: int, total: int, **extra: Any) -> None:
    save_checkpoint(
        last_set=set_name,
        last_set_index=idx,
        total_sets=total,
        **extra,
    )
