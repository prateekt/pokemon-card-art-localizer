from pokemon_card_localizer.pipeline.encounter_utils import (
    best_encounter_match,
    humanize_area_slug,
    infer_game_comparison,
    locations_match,
    pick_best_encounter_for_generic,
    promote_generic_to_named,
    summarize_encounters,
)


def test_humanize_area_slug():
    assert humanize_area_slug("kanto-route-12-area") == "Route 12"
    assert "Sea Route" in humanize_area_slug("kanto-sea-route-19-area")


def test_infer_game_comparison_aligned():
    result = infer_game_comparison("Route 12", False, "Kanto", ["Route 12", "Sea Route 19"])
    assert result["alignment"] == "aligned"


def test_infer_game_comparison_generic_partial():
    result = infer_game_comparison("Generic Kanto Waters", False, "Kanto", ["Sea Route 19"])
    assert result["alignment"] == "partial"


def test_locations_match():
    assert locations_match("Route 12", "route 12")
    assert locations_match("Digletts Cave", "Diglett's Cave")


def test_best_encounter_match_fuzzy():
    match, score = best_encounter_match("Mt Moon", ["Mt. Moon"])
    assert match == "Mt. Moon"
    assert score >= 0.5


def test_pick_best_encounter_for_generic_forest():
    picked = pick_best_encounter_for_generic(
        "Generic Kanto Forest",
        "forest",
        ["Route 7", "Viridian Forest", "Route 3"],
    )
    assert picked == "Viridian Forest"


def test_promote_generic_to_named():
    promoted, notes = promote_generic_to_named(
        "Generic Kanto Grassland",
        "grassland",
        ["Vermilion City", "Route 7", "Route 8"],
    )
    assert promoted in {"Route 7", "Route 8", "Vermilion City"}
    assert notes
