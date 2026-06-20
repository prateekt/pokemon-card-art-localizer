from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests

from pokemon_card_localizer.config import POKEAPI_BASE_URL, POKEAPI_WORKERS, REFERENCE_DIR, ensure_data_dirs
from pokemon_card_localizer.sources.http_client import get_http_session

REGION_CATEGORY_HINTS = {
    "kanto": "Kanto",
    "johto": "Johto",
    "hoenn": "Hoenn",
    "sinnoh": "Sinnoh",
    "unova": "Unova",
    "kalos": "Kalos",
    "alola": "Alola",
    "galar": "Galar",
    "paldea": "Paldea",
}

SET_SERIES_REGION = {
    "Scarlet & Violet": "Paldea",
    "Sword & Shield": "Galar",
    "Sun & Moon": "Alola",
    "XY": "Kalos",
    "Black & White": "Unova",
    "Diamond & Pearl": "Sinnoh",
    "EX": "Hoenn",
    "Neo": "Johto",
    "Base": "Kanto",
    "Gym": "Kanto",
    "E-Card": "Johto",
    "NP": "Kanto",
    "POP": "Kanto",
    "Platinum": "Sinnoh",
    "HeartGold & SoulSilver": "Johto",
    "Call of Legends": "Johto",
    "Legendary Collection": "Kanto",
    "Other": None,
}


class PokeAPICache:
    def __init__(self, base_url: str = POKEAPI_BASE_URL) -> None:
        ensure_data_dirs()
        self.base_url = base_url.rstrip("/")
        self.locations_path = REFERENCE_DIR / "locations.json"
        self.species_path = REFERENCE_DIR / "species_habitats.json"
        self.encounters_path = REFERENCE_DIR / "species_encounters.json"
        self._locations: list[dict[str, Any]] | None = None
        self._species: dict[str, Any] | None = None
        self._encounters: dict[str, Any] | None = None

    def _get(self, path: str) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        session = get_http_session()
        for attempt in range(5):
            try:
                response = session.get(url, timeout=30)
                response.raise_for_status()
                return response.json()
            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"Failed to fetch {url}")

    def _paginate(self, resource: str, limit: int = 100) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        offset = 0
        while True:
            payload = self._get(f"{resource}?limit={limit}&offset={offset}")
            results.extend(payload.get("results", []))
            if payload.get("next") is None:
                break
            offset += limit
        return results

    @staticmethod
    def _infer_category(name: str) -> str:
        lower = name.lower()
        if "route" in lower:
            return "route"
        if any(x in lower for x in ("cave", "cavern", "tunnel")):
            return "cave"
        if any(x in lower for x in ("forest", "woods", "jungle")):
            return "forest"
        if any(x in lower for x in ("mountain", "peak", "volcano")):
            return "mountain"
        if any(x in lower for x in ("sea", "ocean", "beach", "shore", "bay", "lake", "river")):
            return "water"
        if any(x in lower for x in ("city", "town", "village")):
            return "city"
        if any(x in lower for x in ("tower", "building", "lab", "factory", "center")):
            return "building"
        if any(x in lower for x in ("temple", "shrine", "monument", "gate")):
            return "landmark"
        return "unknown"

    @staticmethod
    def _parse_location_region(region_field: Any, region_map: dict[int, str]) -> str | None:
        if isinstance(region_field, dict):
            name = region_field.get("name", "")
            return name.replace("-", " ").title() if name else None
        if isinstance(region_field, int):
            raw = region_map.get(region_field)
            return raw.replace("-", " ").title() if raw else None
        return None

    def build_location_ontology(self, force: bool = False) -> list[dict[str, Any]]:
        if self.locations_path.exists() and not force:
            self._locations = json.loads(self.locations_path.read_text())
            return self._locations

        region_map: dict[int, str] = {}
        for region_item in self._paginate("region"):
            region = self._get(region_item["url"].replace(self.base_url + "/", ""))
            region_map[region["id"]] = region["name"]

        locations: list[dict[str, Any]] = []
        for loc_item in self._paginate("location"):
            loc = self._get(loc_item["url"].replace(self.base_url + "/", ""))
            region_name = self._parse_location_region(loc.get("region"), region_map)
            display_name = loc["name"].replace("-", " ").title()
            locations.append(
                {
                    "location_id": loc["id"],
                    "display_name": display_name,
                    "region": region_name,
                    "category": self._infer_category(display_name),
                }
            )

        locations.extend(
            [
                {"location_id": -1, "display_name": "Abstract/Studio", "region": None, "category": "abstract"},
                {"location_id": -2, "display_name": "Unknown", "region": None, "category": "unknown"},
            ]
        )
        self.locations_path.write_text(json.dumps(locations, indent=2))
        self._locations = locations
        return locations

    def build_species_cache(self, pokedex_ids: list[int] | None = None, force: bool = False) -> dict[str, Any]:
        if self.species_path.exists() and not force and pokedex_ids is None:
            self._species = json.loads(self.species_path.read_text())
            return self._species

        existing: dict[str, Any] = {}
        if self.species_path.exists():
            existing = json.loads(self.species_path.read_text())

        ids = pokedex_ids or list(range(1, 1026))
        pending = [pid for pid in ids if force or str(pid) not in existing]
        if not pending:
            self._species = existing
            return existing

        def fetch_one(pid: int) -> tuple[str, dict[str, Any] | None]:
            key = str(pid)
            try:
                species = self._get(f"pokemon-species/{pid}")
            except requests.RequestException:
                return key, None
            habitat = None
            if species.get("habitat"):
                habitat = species["habitat"].get("name")
            generation = None
            if species.get("generation"):
                generation = species["generation"].get("name")
            entries = []
            for entry in species.get("flavor_text_entries", []):
                if entry.get("language", {}).get("name") == "en":
                    text = entry.get("flavor_text", "").replace("\n", " ").replace("\f", " ")
                    if text and text not in entries:
                        entries.append(text)
                    if len(entries) >= 3:
                        break
            return key, {
                "name": species.get("name"),
                "habitat": habitat,
                "generation": generation,
                "pokedex_entries": entries[:3],
            }

        from pokemon_card_localizer.config import POKEAPI_WORKERS

        workers = min(POKEAPI_WORKERS, max(1, len(pending)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for key, payload in executor.map(fetch_one, pending):
                if payload:
                    existing[key] = payload

        self.species_path.write_text(json.dumps(existing, indent=2))
        self._species = existing
        return existing

    def get_locations(self) -> list[dict[str, Any]]:
        if self._locations is None:
            self.build_location_ontology()
        return self._locations or []

    def get_species(self) -> dict[str, Any]:
        if self._species is None:
            self.build_species_cache()
        return self._species or {}

    @staticmethod
    def region_prior_for_series(series: str | None) -> str | None:
        if not series:
            return None
        return SET_SERIES_REGION.get(series)

    def build_species_encounters_cache(
        self, pokedex_ids: list[int], force: bool = False
    ) -> dict[str, Any]:
        from pokemon_card_localizer.pipeline.encounter_utils import summarize_encounters

        existing: dict[str, Any] = {}
        if self.encounters_path.exists() and not force:
            existing = json.loads(self.encounters_path.read_text())
        elif self.encounters_path.exists():
            existing = json.loads(self.encounters_path.read_text())

        pending = [pid for pid in pokedex_ids if force or str(pid) not in existing]
        if not pending:
            self._encounters = existing
            return existing

        def fetch_one(pid: int) -> tuple[str, dict[str, Any]]:
            key = str(pid)
            species_name = self.get_species().get(key, {}).get("name")
            try:
                raw = self._get(f"pokemon/{pid}/encounters")
                full = summarize_encounters(raw, set_region_prior=None, max_games=999, max_locations_per_game=999)
                return key, {
                    "species_name": species_name,
                    "encounters_by_game": full["encounters_by_game"],
                    "all_regions": self._index_encounters_by_region(full["encounters_by_game"]),
                    "total_encounter_areas": full["total_encounter_areas"],
                    "total_games": full["total_games"],
                }
            except requests.RequestException:
                return key, {
                    "species_name": species_name,
                    "encounters_by_game": [],
                    "encounters_in_set_region": [],
                    "total_encounter_areas": 0,
                    "total_games": 0,
                }

        workers = min(POKEAPI_WORKERS, max(1, len(pending)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for key, payload in executor.map(fetch_one, pending):
                existing[key] = payload

        self.encounters_path.write_text(json.dumps(existing, indent=2))
        self._encounters = existing
        return existing

    @staticmethod
    def _index_encounters_by_region(games: list[dict[str, Any]]) -> dict[str, list[str]]:
        by_region: dict[str, list[str]] = {}
        for game in games:
            region = game.get("region")
            if not region:
                continue
            for loc in game.get("locations", []):
                if loc not in by_region.setdefault(region, []):
                    by_region[region].append(loc)
        return by_region

    def get_encounters(self) -> dict[str, Any]:
        if self._encounters is None:
            if self.encounters_path.exists():
                self._encounters = json.loads(self.encounters_path.read_text())
            else:
                self._encounters = {}
        return self._encounters

    @staticmethod
    def _truncate_games_for_prompt(games: list[dict], set_region_prior: str | None) -> list[dict]:
        sorted_games = sorted(
            games,
            key=lambda g: (
                0 if set_region_prior and g.get("region") == set_region_prior else 1,
                g.get("game_label", ""),
            ),
        )
        out = []
        for game in sorted_games[:8]:
            out.append({**game, "locations": (game.get("locations") or [])[:6]})
        return out

    def get_species_encounters_for_prompt(
        self, pokedex_id: int, set_region_prior: str | None
    ) -> dict[str, Any]:
        from pokemon_card_localizer.pipeline.encounter_utils import summarize_encounters

        key = str(pokedex_id)
        cached = self.get_encounters().get(key)
        if cached:
            games = cached.get("encounters_by_game", [])
            in_region: list[str] = []
            if set_region_prior and cached.get("all_regions"):
                in_region = cached["all_regions"].get(set_region_prior, [])
            elif set_region_prior:
                in_region = [
                    loc
                    for game in games
                    if game.get("region") == set_region_prior
                    for loc in game.get("locations", [])
                ]
            return {
                "encounters_in_set_region": in_region[:20],
                "encounters_by_game": self._truncate_games_for_prompt(games, set_region_prior),
                "total_encounter_areas": cached.get("total_encounter_areas", 0),
            }
        try:
            raw = self._get(f"pokemon/{pokedex_id}/encounters")
            return summarize_encounters(raw, set_region_prior=set_region_prior)
        except requests.RequestException:
            return {
                "encounters_by_game": [],
                "encounters_in_set_region": [],
                "total_encounter_areas": 0,
            }

    def get_full_species_encounters(self, pokedex_id: int, set_region_prior: str | None = None) -> dict[str, Any]:
        cached = self.get_encounters().get(str(pokedex_id), {})
        if not cached:
            return {}
        in_region = []
        if set_region_prior and cached.get("all_regions"):
            in_region = cached["all_regions"].get(set_region_prior, [])
        return {
            **cached,
            "encounters_in_set_region": in_region,
        }
