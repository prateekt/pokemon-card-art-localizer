from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from pokemon_card_localizer.config import REFERENCE_DIR
from pokemon_card_localizer.pipeline.encounter_utils import normalize_location_name

COORDS_PATH = REFERENCE_DIR / "location_coordinates.json"

REGION_CENTROID_PREFIX = "__region__"


@lru_cache(maxsize=1)
def load_coordinate_gazetteer() -> dict[str, dict[str, Any]]:
    if not COORDS_PATH.exists():
        return {}
    rows = json.loads(COORDS_PATH.read_text())
    return {row["display_name"]: row for row in rows}


def _strip_floor_suffix(name: str) -> str:
    text = re.sub(r"\s+\d+F\b", "", name, flags=re.IGNORECASE)
    text = re.sub(r"\s+B\d+F\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+Room\s+\d+\b", "", text, flags=re.IGNORECASE)
    return text.strip()


def _lookup_exact(name: str, gazetteer: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if name in gazetteer:
        return gazetteer[name]
    key = normalize_location_name(name)
    for display_name, row in gazetteer.items():
        if normalize_location_name(display_name) == key:
            return row
    return None


def _region_centroid(region: str | None, gazetteer: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not region:
        return None
    return gazetteer.get(f"{REGION_CENTROID_PREFIX}{region}")


def resolve_coordinates(
    primary_location_name: str,
    primary_region: str | None,
    map_location_type: str,
) -> tuple[float | None, float | None, str | None]:
    """Return latitude, longitude, and geocode_source for a mappable location."""
    gazetteer = load_coordinate_gazetteer()
    if not gazetteer:
        return None, None, None

    if map_location_type == "abstract":
        return None, None, None

    if map_location_type == "generic" and primary_region:
        row = _region_centroid(primary_region, gazetteer)
        if row:
            return row["latitude"], row["longitude"], "region_centroid"
        return None, None, None

    for candidate in (
        primary_location_name,
        _strip_floor_suffix(primary_location_name),
    ):
        row = _lookup_exact(candidate, gazetteer)
        if row:
            return row["latitude"], row["longitude"], "gazetteer"

    if primary_region:
        row = _region_centroid(primary_region, gazetteer)
        if row:
            return row["latitude"], row["longitude"], "region_fallback"

    return None, None, None
