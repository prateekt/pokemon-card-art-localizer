from __future__ import annotations

from pokemon_card_localizer.models import LocationAnnotation
from pokemon_card_localizer.pipeline.encounter_utils import try_upgrade_to_named_encounter

GENERIC_LOCATION_TEMPLATES: dict[str, str] = {
    "grassland": "Generic {region} Grassland",
    "route": "Generic {region} Route",
    "water": "Generic {region} Waters",
    "forest": "Generic {region} Forest",
    "cave": "Generic {region} Cave",
    "mountain": "Generic {region} Mountains",
    "city": "Generic {region} Town",
    "building": "Generic {region} Building",
    "landmark": "Generic {region} Landmark",
    "unknown": "Generic {region} Wilderness",
}


def generic_location_name(region: str, category: str) -> str:
    template = GENERIC_LOCATION_TEMPLATES.get(category, GENERIC_LOCATION_TEMPLATES["unknown"])
    return template.format(region=region)


def build_generic_locations_for_region(region: str) -> list[dict]:
    entries = []
    for idx, (category, template) in enumerate(GENERIC_LOCATION_TEMPLATES.items()):
        entries.append(
            {
                "location_id": -(100 + idx),
                "display_name": template.format(region=region),
                "region": region,
                "category": category,
            }
        )
    return entries


# PokeAPI often omits region on locations; supplement well-known cross-gen places.
SUPPLEMENTAL_LOCATION_REGIONS: dict[str, str] = {
    "eterna forest": "Sinnoh",
    "eterna city": "Sinnoh",
    "lake of rage": "Johto",
    "mt silver": "Johto",
    "mt. silver": "Johto",
    "ice path": "Johto",
    "national park": "Johto",
    "dragon's den": "Johto",
    "dragon den": "Johto",
    "petalburg woods": "Hoenn",
    "fortree city": "Hoenn",
    "meteor falls": "Hoenn",
    "celestic town": "Sinnoh",
    "mt coronet": "Sinnoh",
    "snowpoint temple": "Sinnoh",
    "twilight thicket": "Sinnoh",
    "nacrene city": "Unova",
    "castelia city": "Unova",
    "village bridge": "Unova",
    "lumiose city": "Kalos",
    "coumarine city": "Kalos",
    "mauville city": "Hoenn",
    "oldale town": "Hoenn",
    "route 101": "Hoenn",
    "route 1": "Kanto",
    "route 2": "Kanto",
    "route 3": "Kanto",
    "viridian forest": "Kanto",
    "digletts cave": "Kanto",
    "diglett's cave": "Kanto",
    "seafoam islands": "Kanto",
    "rock tunnel": "Kanto",
    "cerulean cave": "Kanto",
    "mt moon": "Kanto",
    "power plant": "Kanto",
}


def lookup_location_region(display_name: str, locations: list[dict]) -> str | None:
    key = display_name.lower().strip()
    if key in SUPPLEMENTAL_LOCATION_REGIONS:
        return SUPPLEMENTAL_LOCATION_REGIONS[key]
    for loc in locations:
        if loc["display_name"].lower() == key:
            return loc.get("region")
    return None


def is_named_non_set_location(name: str, set_region_prior: str) -> bool:
    """True when a specific named location belongs to a different region than the set."""
    if name.startswith("Generic ") or name in ("Unknown", "Abstract/Studio"):
        return False
    loc_region = SUPPLEMENTAL_LOCATION_REGIONS.get(name.lower().strip())
    if loc_region and loc_region != set_region_prior:
        return True
    return False


def correct_annotation(
    annotation: LocationAnnotation,
    set_region_prior: str | None,
    locations: list[dict],
    encounters_in_set_region: list[str] | None = None,
) -> tuple[LocationAnnotation, list[str]]:
    """Apply deterministic fixes for common model errors. Returns corrected annotation and correction notes."""
    notes: list[str] = []
    ann = annotation.model_copy(deep=True)

    if ann.is_abstract_background or ann.primary_location_name == "Abstract/Studio":
        return ann, notes

    if not set_region_prior:
        return ann, notes

    ontology_region = lookup_location_region(ann.primary_location_name, locations)
    effective_region = ann.primary_region or ontology_region

    # Named location from another region (ontology null or explicit mismatch)
    if is_named_non_set_location(ann.primary_location_name, set_region_prior) and ann.confidence < 0.95:
        generic = generic_location_name(set_region_prior, ann.location_category)
        notes.append(
            f"wrong_region_location: {ann.primary_location_name} -> {generic}"
        )
        ann.primary_location_name = generic
        ann.primary_region = set_region_prior
        ann.confidence = min(ann.confidence, 0.75)
        effective_region = set_region_prior

    # Cross-region species lore overriding set theme (e.g. Lake of Rage on a Kanto set card)
    elif effective_region and effective_region != set_region_prior and ann.confidence < 0.95:
        generic = generic_location_name(set_region_prior, ann.location_category)
        notes.append(
            f"region_mismatch: {ann.primary_location_name} ({effective_region}) -> {generic}"
        )
        ann.primary_location_name = generic
        ann.primary_region = set_region_prior
        ann.confidence = min(ann.confidence, 0.75)
        effective_region = set_region_prior

    # Named location with missing/wrong region in ontology (e.g. Eterna Forest on Base Set)
    elif (
        ann.primary_location_name not in ("Unknown", "Abstract/Studio")
        and ontology_region
        and ontology_region != set_region_prior
        and ann.confidence < 0.95
    ):
        generic = generic_location_name(set_region_prior, ann.location_category)
        notes.append(
            f"wrong_region_location: {ann.primary_location_name} -> {generic}"
        )
        ann.primary_location_name = generic
        ann.primary_region = set_region_prior
        ann.confidence = min(ann.confidence, 0.75)
        effective_region = set_region_prior

    # Fill missing region when location is in-set or generic
    if not ann.primary_region and set_region_prior:
        ann.primary_region = set_region_prior
        notes.append("filled_primary_region_from_set_prior")

    # Prefer generic biome over high-confidence Unknown
    if ann.primary_location_name == "Unknown":
        generic = generic_location_name(set_region_prior, ann.location_category)
        notes.append(f"unknown_to_generic: -> {generic}")
        ann.primary_location_name = generic
        ann.primary_region = set_region_prior
        ann.confidence = min(ann.confidence, 0.72)

    if encounters_in_set_region:
        upgraded, upgrade_notes = try_upgrade_to_named_encounter(
            ann.primary_location_name,
            ann.location_category,
            set_region_prior,
            encounters_in_set_region,
        )
        if upgraded != ann.primary_location_name:
            ann.primary_location_name = upgraded
            notes.extend(upgrade_notes)
            ann.confidence = min(max(ann.confidence, 0.78), 0.92)

    return ann, notes
