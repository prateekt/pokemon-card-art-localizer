#!/usr/bin/env python3
"""Generate data/reference/location_coordinates.json from base landmark coords."""

from __future__ import annotations

import json
from pathlib import Path

REFERENCE_DIR = Path(__file__).resolve().parents[1] / "data" / "reference"

# Approximate lat/lon for Kanto/Johto game locations (Kantō region, Japan).
# Coordinates are schematic — suitable for map pins, not navigation.
BASE: dict[str, tuple[float, float]] = {
    "Pallet Town": (35.540, 139.445),
    "Viridian City": (35.620, 139.440),
    "Viridian Forest": (35.585, 139.455),
    "Pewter City": (36.450, 139.550),
    "Mt. Moon": (36.480, 139.565),
    "Cerulean City": (36.050, 139.505),
    "Cerulean Cave": (36.080, 139.495),
    "Vermilion City": (35.440, 139.650),
    "Rock Tunnel": (36.020, 139.535),
    "Lavender Town": (36.080, 139.520),
    "Celadon City": (35.950, 139.555),
    "Saffron City": (36.120, 139.465),
    "Fuchsia City": (35.350, 139.680),
    "Safari Zone": (35.370, 139.670),
    "Seafoam Islands": (34.780, 139.390),
    "Cinnabar Island": (34.750, 139.380),
    "Power Plant": (36.040, 139.545),
    "Digletts Cave": (35.900, 139.480),
    "Pokemon Tower": (36.085, 139.518),
    "Pokemon Mansion": (35.365, 139.675),
    "Victory Road": (36.520, 139.485),
    "Route 23": (36.500, 139.470),
    "New Bark Town": (35.720, 139.850),
    "Cherrygrove City": (35.750, 139.830),
    "Violet City": (35.780, 139.815),
    "Azalea Town": (35.820, 139.790),
    "Goldenrod City": (36.080, 139.750),
    "National Park": (36.060, 139.735),
    "Ecruteak City": (36.150, 139.700),
    "Olivine City": (36.050, 139.900),
    "Cianwood City": (35.880, 139.950),
    "Lake Of Rage": (36.220, 139.780),
    "Mahogany Town": (36.200, 139.760),
    "Blackthorn City": (36.350, 139.880),
    "Mt. Silver": (36.420, 139.920),
    "Ilex Forest": (35.800, 139.770),
    "Union Cave": (35.770, 139.805),
    "Slowpoke Well": (35.790, 139.800),
    "Ruins Of Alph": (35.850, 139.760),
    "Dark Cave": (35.810, 139.785),
    "Sprout Tower": (35.775, 139.810),
    "Whirl Islands": (35.920, 139.930),
    "Mt. Mortar": (36.180, 139.820),
    "Ice Path": (36.330, 139.870),
    "Dragon's Den": (36.340, 139.875),
    "Berry Forest": (35.375, 139.665),
    "Kindle Road": (34.820, 139.400),
    "Treasure Beach": (35.330, 139.690),
    "Four Island": (34.650, 139.250),
    "Navel Rock": (34.600, 139.200),
    "Altering Cave": (35.340, 139.695),
    "Water Labyrinth": (35.325, 139.700),
    "Sevault Canyon": (34.700, 139.320),
    "Lost Cave": (35.345, 139.688),
    "Professor Elm's Lab": (35.718, 139.852),
    "Goldenrod Game Corner": (36.082, 139.748),
    "Pokecenter": (36.050, 139.505),
    "Roaming Kanto": (36.050, 139.450),
}

REGION_CENTROIDS: dict[str, tuple[float, float]] = {
    "Kanto": (35.950, 139.520),
    "Johto": (36.050, 139.780),
    "Hoenn": (34.500, 135.800),
    "Sinnoh": (43.500, 141.200),
    "Unova": (40.700, -74.000),
    "Kalos": (48.800, 2.300),
    "Alola": (21.300, -157.800),
    "Galar": (52.500, -1.800),
    "Paldea": (40.400, -3.700),
}

KANTO_ROUTES: dict[int, tuple[float, float]] = {
    1: (35.575, 139.442),
    3: (36.200, 139.520),
    4: (36.350, 139.535),
    5: (36.100, 139.470),
    7: (35.850, 139.490),
    9: (36.060, 139.530),
    10: (36.085, 139.518),
    11: (36.070, 139.540),
    12: (35.550, 139.620),
    14: (35.480, 139.640),
    15: (35.420, 139.655),
    16: (35.700, 139.580),
    17: (35.650, 139.600),
    18: (35.500, 139.665),
    22: (35.560, 139.430),
    23: (36.500, 139.470),
    24: (36.030, 139.490),
    28: (36.280, 139.820),
    29: (35.735, 139.845),
    32: (35.765, 139.808),
    33: (35.755, 139.800),
    34: (35.820, 139.775),
    35: (35.900, 139.755),
    36: (35.980, 139.745),
    37: (36.020, 139.730),
    39: (36.100, 139.720),
    42: (36.160, 139.810),
    43: (36.190, 139.795),
    45: (36.280, 139.850),
    47: (36.300, 139.900),
}

JOHTO_ROUTES: dict[int, tuple[float, float]] = {
    29: (35.735, 139.845),
    32: (35.765, 139.808),
    33: (35.755, 139.800),
    34: (35.820, 139.775),
    35: (35.900, 139.755),
    36: (35.980, 139.745),
    37: (36.020, 139.730),
    39: (36.100, 139.720),
    42: (36.160, 139.810),
    43: (36.190, 139.795),
    45: (36.280, 139.850),
    47: (36.300, 139.900),
}

SEA_ROUTES: dict[int, tuple[float, float]] = {
    19: (35.520, 139.630),
    21: (35.480, 139.600),
    40: (36.020, 139.910),
    41: (35.900, 139.940),
}


def _entry(name: str, lat: float, lon: float, region: str | None = None) -> dict:
    return {"display_name": name, "latitude": lat, "longitude": lon, "region": region}


def build_gazetteer() -> list[dict]:
    entries: dict[str, dict] = {}

    def add(name: str, lat: float, lon: float, region: str | None = None) -> None:
        entries[name] = _entry(name, lat, lon, region)

    for name, (lat, lon) in BASE.items():
        region = "Johto" if name in {
            "New Bark Town", "Cherrygrove City", "Violet City", "Azalea Town",
            "Goldenrod City", "National Park", "Ecruteak City", "Olivine City",
            "Cianwood City", "Lake Of Rage", "Mahogany Town", "Blackthorn City",
            "Mt. Silver", "Ilex Forest", "Union Cave", "Slowpoke Well",
            "Ruins Of Alph", "Dark Cave", "Sprout Tower", "Whirl Islands",
            "Mt. Mortar", "Ice Path", "Dragon's Den", "Professor Elm's Lab",
            "Goldenrod Game Corner",
        } else "Kanto"
        add(name, lat, lon, region)

    for region_name, (lat, lon) in REGION_CENTROIDS.items():
        add(f"__region__{region_name}", lat, lon, region_name)

    for num, coords in KANTO_ROUTES.items():
        add(f"Route {num}", coords[0], coords[1], "Kanto")

    for num, coords in SEA_ROUTES.items():
        add(f"Sea Route {num}", coords[0], coords[1], "Kanto" if num in (19, 21) else "Johto")

    # Floor / variant aliases inherit from base with tiny offsets
    variants = {
        "Cerulean Cave 1F": "Cerulean Cave",
        "Cerulean Cave 2F": "Cerulean Cave",
        "Cerulean Cave B1F": "Cerulean Cave",
        "Mt. Moon 1F": "Mt. Moon",
        "Mt. Moon B2F": "Mt. Moon",
        "Rock Tunnel 1F": "Rock Tunnel",
        "Rock Tunnel B1F": "Rock Tunnel",
        "Seafoam Islands 1F": "Seafoam Islands",
        "Seafoam Islands B1F": "Seafoam Islands",
        "Seafoam Islands B2F": "Seafoam Islands",
        "Seafoam Islands B3F": "Seafoam Islands",
        "Seafoam Islands B4F": "Seafoam Islands",
        "Pokemon Mansion 1F": "Pokemon Mansion",
        "Pokemon Mansion B1F": "Pokemon Mansion",
        "Pokemon Tower 3F": "Pokemon Tower",
        "Pokemon Tower 5F": "Pokemon Tower",
        "Pokemon Tower 7F": "Pokemon Tower",
        "Victory Road 1 1F": "Victory Road",
        "Victory Road 2 1F": "Victory Road",
        "Victory Road 2 2F": "Victory Road",
        "Safari Zone Middle": "Safari Zone",
        "Safari Zone 1 East": "Safari Zone",
        "Safari Zone 2 North": "Safari Zone",
        "Safari Zone Zone Meadow": "Safari Zone",
        "Safari Zone Zone Rocky Beach": "Safari Zone",
        "Ruins Of Alph Interior A": "Ruins Of Alph",
        "Ruins Of Alph Interior D": "Ruins Of Alph",
        "Ruins Of Alph Outside": "Ruins Of Alph",
        "Dark Cave Violet City Entrance": "Dark Cave",
        "Dark Cave Blackthorn City Entrance": "Dark Cave",
        "Altering Cave A": "Altering Cave",
        "Altering Cave I": "Altering Cave",
        "Whirl Islands 1F": "Whirl Islands",
        "Ice Path 1F": "Ice Path",
        "Mt. Silver 1F": "Mt. Silver",
        "Mt. Silver 2F": "Mt. Silver",
        "Mt. Silver Mountainside": "Mt. Silver",
        "Mt. Ember": (34.800, 139.410),
        "Mt. Ember Summit": (34.810, 139.405),
        "Lost Cave Room 1": "Lost Cave",
        "Celadon City Gym": "Celadon City",
        "Cerulean City Gym": "Cerulean City",
        "Viridian City Gym": "Viridian City",
        "Vermilion City Gym": "Vermilion City",
        "Pewter City Gym": "Pewter City",
        "Fuchsia City Gym": "Fuchsia City",
        "Saffron City Gym": "Saffron City",
        "Cinnabar City Gym": "Cinnabar Island",
        "Celadon City Prize Corner": "Celadon City",
        "Pewter City Pewter Museum Of Science": "Pewter City",
        "Goldenrod City Bills House": "Goldenrod City",
        "Cinnabar Island Cinnabar Lab": "Cinnabar Island",
    }

    for variant, parent in variants.items():
        if isinstance(parent, tuple):
            add(variant, parent[0], parent[1], "Kanto")
            continue
        base = entries.get(parent)
        if base:
            add(variant, base["latitude"], base["longitude"], base.get("region"))

    return sorted(entries.values(), key=lambda e: e["display_name"])


def main() -> None:
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    out = REFERENCE_DIR / "location_coordinates.json"
    gazetteer = build_gazetteer()
    out.write_text(json.dumps(gazetteer, indent=2))
    print(f"Wrote {len(gazetteer)} entries to {out}")


if __name__ == "__main__":
    main()
