from __future__ import annotations

import json
from typing import Any

from pokemon_card_localizer.models import CardRecord
from pokemon_card_localizer.pipeline.location_corrections import build_generic_locations_for_region
from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache


class ReferenceAgent:
    def __init__(self, cache: PokeAPICache | None = None) -> None:
        self.cache = cache or PokeAPICache()

    def build_reference_data(
        self, pokedex_ids: list[int] | None = None, force: bool = False
    ) -> dict[str, Any]:
        locations = self.cache.build_location_ontology(force=force)
        species = self.cache.build_species_cache(pokedex_ids=pokedex_ids, force=force)
        encounters = {}
        if pokedex_ids:
            encounters = self.cache.build_species_encounters_cache(pokedex_ids, force=force)
        return {
            "locations": len(locations),
            "species": len(species),
            "encounters": len(encounters),
        }

    def build_card_context(self, card: CardRecord, max_candidates: int = 30) -> dict[str, Any]:
        region_prior = self.cache.region_prior_for_series(card.set_series)
        species_data = []
        for pid in card.national_pokedex_numbers:
            entry = self.cache.get_species().get(str(pid), {})
            if not entry:
                entry = {"name": None, "habitat": None, "pokedex_entries": []}
            game_encounters = self.cache.get_species_encounters_for_prompt(pid, region_prior)
            species_data.append(
                {
                    "pokedex_id": pid,
                    **entry,
                    "game_encounters": game_encounters,
                }
            )

        candidates = self._filter_location_candidates(region_prior, species_data, max_candidates)

        return {
            "card_id": card.id,
            "name": card.name,
            "number": card.number,
            "set_name": card.set_name,
            "set_series": card.set_series,
            "artist": card.artist,
            "flavor_text": card.flavor_text,
            "supertype": card.supertype,
            "subtypes": card.subtypes,
            "species_context": species_data,
            "set_region_prior": region_prior,
            "location_candidates": candidates[: max_candidates + 10],
        }

    def get_game_encounters_export(self, card: CardRecord) -> dict[str, Any]:
        region_prior = self.cache.region_prior_for_series(card.set_series)
        by_species: dict[str, Any] = {}
        all_in_region: list[str] = []
        for pid in card.national_pokedex_numbers:
            full = self.cache.get_full_species_encounters(pid, region_prior)
            by_species[str(pid)] = full
            for loc in full.get("encounters_in_set_region", []):
                if loc not in all_in_region:
                    all_in_region.append(loc)
        return {
            "by_species": by_species,
            "encounters_in_set_region": all_in_region,
        }

    def get_merge_metadata(self, card: CardRecord) -> tuple[str | None, list[str], dict[str, Any]]:
        """Lightweight merge inputs without building full vision prompt context."""
        region_prior = self.cache.region_prior_for_series(card.set_series)
        species = self.cache.get_species()
        habitats = [
            species.get(str(pid), {}).get("habitat")
            for pid in card.national_pokedex_numbers
            if species.get(str(pid), {}).get("habitat")
        ]
        game_export = self.get_game_encounters_export(card)
        return region_prior, habitats, game_export

    def _filter_location_candidates(
        self,
        region_prior: str | None,
        species_data: list[dict[str, Any]],
        max_candidates: int,
    ) -> list[dict[str, Any]]:
        locations = self.cache.get_locations()
        habitats = {s.get("habitat") for s in species_data if s.get("habitat")}
        special_names = {"Abstract/Studio", "Unknown"}
        seen: set[str] = set()
        ordered: list[dict[str, Any]] = []

        def add(loc: dict[str, Any]) -> None:
            name = loc["display_name"]
            if name in seen or name in special_names:
                return
            seen.add(name)
            ordered.append(loc)

        encounter_names: list[str] = []
        for sp in species_data:
            for loc_name in sp.get("game_encounters", {}).get("encounters_in_set_region", []):
                if loc_name not in encounter_names:
                    encounter_names.append(loc_name)
        for loc_name in encounter_names:
            add(
                {
                    "location_id": -500,
                    "display_name": loc_name,
                    "region": region_prior,
                    "category": "route",
                }
            )

        if region_prior:
            for generic in build_generic_locations_for_region(region_prior):
                add(generic)

        def score(loc: dict[str, Any]) -> int:
            name = loc["display_name"]
            if name in special_names:
                return 0
            if name.startswith("Generic "):
                return 5 if region_prior and loc.get("region") == region_prior else 1
            value = 0
            if region_prior and loc.get("region") == region_prior:
                value += 3
            category = loc.get("category", "")
            if habitats:
                for habitat in habitats:
                    if habitat and habitat in category:
                        value += 2
                    if habitat == "mountain" and category == "mountain":
                        value += 2
                    if habitat == "forest" and category == "forest":
                        value += 2
                    if habitat in ("sea", "waters-edge") and category == "water":
                        value += 2
                    if habitat == "cave" and category == "cave":
                        value += 2
            return value

        set_region_locs = [
            loc for loc in locations if region_prior and loc.get("region") == region_prior
        ]
        set_region_locs.sort(key=score, reverse=True)
        for loc in set_region_locs:
            add(loc)
            if len(ordered) >= max_candidates:
                break

        special = [loc for loc in locations if loc["display_name"] in special_names]
        return ordered[:max_candidates] + special

    def context_to_json(self, card: CardRecord) -> str:
        return json.dumps(self.build_card_context(card), indent=2)
