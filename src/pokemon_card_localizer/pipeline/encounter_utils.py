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


def category_from_generic_label(primary_location: str) -> str:
    """Infer biome category from labels like 'Generic Kanto Forest'."""
    label = primary_location.removeprefix("Generic ").strip().lower()
    for prefix in REGION_PREFIXES:
        if label.startswith(prefix):
            label = label[len(prefix) :].strip()
            break
    if "forest" in label or "woods" in label:
        return "forest"
    if "water" in label:
        return "water"
    if "cave" in label:
        return "cave"
    if "mountain" in label:
        return "mountain"
    if "grassland" in label:
        return "grassland"
    if "route" in label:
        return "route"
    if "building" in label:
        return "building"
    if "town" in label or "city" in label:
        return "city"
    if "landmark" in label:
        return "landmark"
    return "unknown"


def filter_encounters_by_category(category: str, encounters: list[str]) -> list[str]:
    category = category.lower()
    if category == "forest":
        return [loc for loc in encounters if "forest" in loc.lower() or "woods" in loc.lower()]
    if category == "water":
        return [
            loc
            for loc in encounters
            if any(
                token in loc.lower()
                for token in ("route", "sea", "cave", "island", "lake", "shore", "water", "beach", "bay")
            )
        ]
    if category == "cave":
        return [loc for loc in encounters if any(token in loc.lower() for token in ("cave", "tunnel", "cavern"))]
    if category in ("route", "grassland"):
        return [loc for loc in encounters if "route" in loc.lower()]
    if category == "mountain":
        return [
            loc
            for loc in encounters
            if any(token in loc.lower() for token in ("mountain", "volcano", "victory road", "mt.", "mt "))
        ]
    if category == "building":
        return [
            loc
            for loc in encounters
            if any(token in loc.lower() for token in ("tower", "plant", "mansion", "building", "lab", "center", "gym"))
        ]
    if category in ("city", "landmark"):
        return [loc for loc in encounters if any(token in loc.lower() for token in ("city", "town", "park", "zone"))]
    return encounters


def _landmark_score(name: str, category: str) -> int:
    lower = name.lower()
    score = 0
    if "route" in lower and not any(token in lower for token in ("forest", "zone", "sea")):
        score -= 2
    if category == "forest" and ("forest" in lower or "woods" in lower):
        score += 5
    if category == "water" and any(token in lower for token in ("sea", "island", "beach", "lake", "shore", "bay")):
        score += 5
    if category == "cave" and any(token in lower for token in ("cave", "tunnel", "cavern")):
        score += 5
    if category == "mountain" and any(token in lower for token in ("mountain", "victory road", "volcano", "mt.")):
        score += 5
    if category == "building" and any(token in lower for token in ("tower", "plant", "mansion", "lab", "center")):
        score += 5
    if category == "grassland" and "route" in lower:
        score += 1
    if category in ("city", "landmark") and any(token in lower for token in ("city", "town", "park")):
        score += 4
    if category == "unknown" and any(token in lower for token in ("forest", "cave", "zone", "city", "island", "tower")):
        score += 2
    return score


def pick_best_encounter_for_generic(
    primary_location: str,
    location_category: str,
    encounters_in_set_region: list[str],
) -> str | None:
    """Choose the best named encounter for a generic biome label."""
    if not primary_location.startswith("Generic ") or not encounters_in_set_region:
        return None

    category = location_category.lower() or category_from_generic_label(primary_location)
    filtered = filter_encounters_by_category(category, encounters_in_set_region)
    pool = filtered if filtered else encounters_in_set_region

    if len(pool) == 1:
        return pool[0]

    generic_label = primary_location.removeprefix("Generic ").strip()
    best, score = best_encounter_match(generic_label, pool)
    if best and score >= 0.25:
        return best

    ranked = sorted(pool, key=lambda name: _landmark_score(name, category), reverse=True)
    if ranked and _landmark_score(ranked[0], category) > 0:
        return ranked[0]

    if filtered:
        return filtered[0]
    return None


def promote_generic_to_named(
    primary_location: str,
    location_category: str,
    encounters_in_set_region: list[str],
    closest_game_location: str | None = None,
) -> tuple[str, list[str]]:
    notes: list[str] = []
    if not primary_location.startswith("Generic ") or not encounters_in_set_region:
        return primary_location, notes

    picked = pick_best_encounter_for_generic(
        primary_location, location_category, encounters_in_set_region
    )
    if (
        not picked
        and closest_game_location
        and closest_game_location in encounters_in_set_region
    ):
        picked = closest_game_location

    if picked and picked != primary_location:
        notes.append(f"generic_to_named_encounter: {primary_location} -> {picked}")
        return picked, notes
    return primary_location, notes


def infer_game_comparison(
    primary_location: str,
    is_abstract: bool,
    set_region_prior: str | None,
    encounters_in_set_region: list[str],
    location_category: str = "unknown",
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
        closest = pick_best_encounter_for_generic(
            primary_location, location_category, encounters_in_set_region
        ) or encounters_in_set_region[0]
        return {
            "alignment": "partial",
            "closest_game_location": closest,
            "closest_game": None,
            "note": (
                f"Generic biome used; species appears in {set_region_prior or 'set region'} "
                f"at areas including {closest}."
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
    """If generic, try to snap to a matching named encounter in set region."""
    _ = set_region_prior
    return promote_generic_to_named(primary_location, location_category, encounters_in_set_region)
