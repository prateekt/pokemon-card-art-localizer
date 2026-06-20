from __future__ import annotations

import re
from typing import Any

REGION_PREFIXES = (
    "kanto",
    "johto",
    "hoenn",
    "sinnoh",
    "unova",
    "kalos",
    "alola",
    "galar",
    "paldea",
    "hisui",
    "orre",
    "fiore",
    "almia",
    "oblivia",
    "ransei",
)

# Map PokeAPI version slug -> (display label, main region)
VERSION_REGION_HINTS: dict[str, str] = {
    "red": "Kanto",
    "blue": "Kanto",
    "yellow": "Kanto",
    "gold": "Johto",
    "silver": "Johto",
    "crystal": "Johto",
    "ruby": "Hoenn",
    "sapphire": "Hoenn",
    "emerald": "Hoenn",
    "firered": "Kanto",
    "leafgreen": "Kanto",
    "diamond": "Sinnoh",
    "pearl": "Sinnoh",
    "platinum": "Sinnoh",
    "heartgold": "Johto",
    "soulsilver": "Johto",
    "black": "Unova",
    "white": "Unova",
    "black-2": "Unova",
    "white-2": "Unova",
    "x": "Kalos",
    "y": "Kalos",
    "omega-ruby": "Hoenn",
    "alpha-sapphire": "Hoenn",
    "sun": "Alola",
    "moon": "Alola",
    "ultra-sun": "Alola",
    "ultra-moon": "Alola",
    "lets-go-pikachu": "Kanto",
    "lets-go-eevee": "Kanto",
    "sword": "Galar",
    "shield": "Galar",
    "scarlet": "Paldea",
    "violet": "Paldea",
    "legends-arceus": "Hisui",
}


def humanize_area_slug(slug: str) -> str:
    """kanto-route-12-area -> Route 12; kanto-sea-route-19-area -> Sea Route 19."""
    text = slug.replace("-area", "").strip("-")
    parts = text.split("-")
    while parts and parts[0] in REGION_PREFIXES:
        parts = parts[1:]
    if not parts:
        return slug.replace("-", " ").title()
    phrase = " ".join(parts)
    phrase = phrase.replace("sea route", "Sea Route")
    phrase = phrase.replace("route", "Route")
    phrase = phrase.replace("mt ", "Mt. ")
    phrase = re.sub(r"\barea\b", "", phrase).strip()
    return phrase.title()


def version_label(version_slug: str) -> str:
    return version_slug.replace("-", " ").title()


def region_for_version(version_slug: str, area_slug: str) -> str | None:
    if version_slug in VERSION_REGION_HINTS:
        return VERSION_REGION_HINTS[version_slug]
    for prefix, region in (
        ("kanto", "Kanto"),
        ("johto", "Johto"),
        ("hoenn", "Hoenn"),
        ("sinnoh", "Sinnoh"),
        ("unova", "Unova"),
        ("kalos", "Kalos"),
        ("alola", "Alola"),
        ("galar", "Galar"),
        ("paldea", "Paldea"),
        ("hisui", "Hisui"),
    ):
        if area_slug.startswith(prefix):
            return region
    return None


def normalize_location_name(name: str) -> str:
    text = name.strip().lower()
    text = text.replace("'", "").replace("'", "").replace("`", "")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _location_tokens(name: str) -> set[str]:
    return {t for t in normalize_location_name(name).split() if len(t) > 1}


def location_similarity(a: str, b: str) -> float:
    """Token overlap score in [0, 1] for fuzzy location matching."""
    ta, tb = _location_tokens(a), _location_tokens(b)
    if not ta or not tb:
        return 0.0
    overlap = len(ta & tb)
    return overlap / max(len(ta), len(tb))


def locations_match(a: str, b: str) -> bool:
    na, nb = normalize_location_name(a), normalize_location_name(b)
    if na == nb:
        return True
    if na in nb or nb in na:
        return True
    return location_similarity(a, b) >= 0.75


def best_encounter_match(
    primary_location: str,
    candidates: list[str],
) -> tuple[str | None, float]:
    best_loc: str | None = None
    best_score = 0.0
    for loc in candidates:
        if locations_match(primary_location, loc):
            return loc, 1.0
        score = location_similarity(primary_location, loc)
        if score > best_score:
            best_score = score
            best_loc = loc
    if best_score >= 0.5:
        return best_loc, best_score
    return None, best_score


def summarize_encounters(
    raw_encounters: list[dict[str, Any]],
    set_region_prior: str | None = None,
    max_games: int = 8,
    max_locations_per_game: int = 6,
) -> dict[str, Any]:
    """Group PokeAPI /pokemon/{id}/encounters into per-game location lists."""
    by_game: dict[str, dict[str, Any]] = {}

    for entry in raw_encounters:
        area_slug = entry["location_area"]["name"]
        display = humanize_area_slug(area_slug)
        for vd in entry.get("version_details", []):
            game_id = vd["version"]["name"]
            region = region_for_version(game_id, area_slug)
            bucket = by_game.setdefault(
                game_id,
                {
                    "game_id": game_id,
                    "game_label": version_label(game_id),
                    "region": region,
                    "locations": [],
                },
            )
            if display not in bucket["locations"]:
                bucket["locations"].append(display)

    encounters_by_game = sorted(by_game.values(), key=lambda g: g["game_label"])
    all_in_set_region: list[str] = []
    if set_region_prior:
        for game in encounters_by_game:
            if game.get("region") == set_region_prior:
                for loc in game["locations"]:
                    if loc not in all_in_set_region:
                        all_in_set_region.append(loc)

    prompt_games = encounters_by_game[:max_games]
    for game in prompt_games:
        game["locations"] = game["locations"][:max_locations_per_game]

    return {
        "encounters_by_game": prompt_games,
        "encounters_in_set_region": all_in_set_region[:20],
        "total_encounter_areas": len(raw_encounters),
        "total_games": len(encounters_by_game),
    }


def infer_game_comparison(
    primary_location: str,
    is_abstract: bool,
    set_region_prior: str | None,
    encounters_in_set_region: list[str],
) -> dict[str, Any]:
    if is_abstract or primary_location == "Abstract/Studio":
        return {
            "alignment": "not_applicable",
            "closest_game_location": None,
            "closest_game": None,
            "note": "Non-environmental or studio art; no game location comparison.",
        }
    if not encounters_in_set_region:
        return {
            "alignment": "not_applicable",
            "closest_game_location": None,
            "closest_game": None,
            "note": "No wild encounter data for this species in PokeAPI.",
        }

    for loc in encounters_in_set_region:
        if locations_match(primary_location, loc):
            return {
                "alignment": "aligned",
                "closest_game_location": loc,
                "closest_game": None,
                "note": f"Art location matches a known {set_region_prior or 'set-region'} encounter area.",
            }

    closest, score = best_encounter_match(primary_location, encounters_in_set_region)
    if closest and score >= 0.5 and not primary_location.startswith("Generic "):
        return {
            "alignment": "partial" if score < 1.0 else "aligned",
            "closest_game_location": closest,
            "closest_game": None,
            "note": (
                f"Art location '{primary_location}' is similar to encounter area '{closest}' "
                f"(similarity {score:.0%})."
            ),
        }

    if primary_location.startswith("Generic "):
        return {
            "alignment": "partial",
            "closest_game_location": encounters_in_set_region[0],
            "closest_game": None,
            "note": (
                f"Generic biome used; species appears in {set_region_prior or 'set region'} "
                f"at areas including {encounters_in_set_region[0]}."
            ),
        }

    closest = encounters_in_set_region[0]
    return {
        "alignment": "partial",
        "closest_game_location": closest,
        "closest_game": None,
        "note": (
            f"Named art location '{primary_location}' not in encounter list; "
            f"nearest set-region encounter is {closest}."
        ),
    }


def classify_map_location(primary_location: str, is_abstract: bool) -> tuple[bool, str]:
    if is_abstract or primary_location == "Abstract/Studio":
        return False, "abstract"
    if primary_location.startswith("Generic "):
        return True, "generic"
    if primary_location in ("Unknown",):
        return False, "unmapped"
    return True, "named"


def try_upgrade_to_named_encounter(
    primary_location: str,
    location_category: str,
    set_region_prior: str | None,
    encounters_in_set_region: list[str],
) -> tuple[str, list[str]]:
    """If generic, try to snap to a single matching named encounter in set region."""
    notes: list[str] = []
    if not primary_location.startswith("Generic ") or not encounters_in_set_region:
        return primary_location, notes

    category = location_category.lower()
    filtered = encounters_in_set_region
    if category == "forest":
        filtered = [l for l in filtered if "forest" in l.lower() or "woods" in l.lower()]
    elif category == "water":
        filtered = [l for l in filtered if any(x in l.lower() for x in ("route", "sea", "cave", "island", "lake", "shore", "water"))]
    elif category == "cave":
        filtered = [l for l in filtered if any(x in l.lower() for x in ("cave", "tunnel", "cavern"))]
    elif category == "route" or category == "grassland":
        filtered = [l for l in filtered if "route" in l.lower()]

    if len(filtered) == 1:
        notes.append(f"generic_to_named_encounter: {primary_location} -> {filtered[0]}")
        return filtered[0], notes
    if len(filtered) > 1:
        # Prefer the encounter whose name best matches the generic category label.
        generic_label = primary_location.removeprefix("Generic ").strip()
        best, score = best_encounter_match(generic_label, filtered)
        if best and score >= 0.35:
            notes.append(f"generic_to_named_encounter: {primary_location} -> {best}")
            return best, notes
    return primary_location, notes
