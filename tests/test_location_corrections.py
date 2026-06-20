from pokemon_card_localizer.models import LocationAnnotation
from pokemon_card_localizer.pipeline.location_corrections import (
    correct_annotation,
    generic_location_name,
)


def test_region_mismatch_corrected():
    ann = LocationAnnotation(
        card_id="base1-6",
        primary_location_name="Lake Of Rage",
        primary_region="Johto",
        location_category="water",
        confidence=0.9,
        evidence_sources=["habitat"],
        is_abstract_background=False,
        reasoning="Species lore",
    )
    locations = [{"display_name": "Lake Of Rage", "region": "Johto", "category": "water"}]
    fixed, notes = correct_annotation(
        ann, "Kanto", locations, encounters_in_set_region=["Sea Route 19", "Route 12"]
    )
    assert fixed.primary_location_name == "Sea Route 19"
    assert fixed.primary_region == "Kanto"
    assert any("region_mismatch" in n or "wrong_region_location" in n for n in notes)
    assert any("generic_to_named_encounter" in n for n in notes)


def test_unknown_becomes_generic():
    ann = LocationAnnotation(
        card_id="base1-18",
        primary_location_name="Unknown",
        primary_region="Kanto",
        location_category="water",
        confidence=0.9,
        evidence_sources=["art"],
        is_abstract_background=False,
        reasoning="Generic water",
    )
    fixed, notes = correct_annotation(ann, "Kanto", [])
    assert fixed.primary_location_name == "Generic Kanto Waters"
    assert any("unknown_to_generic" in n for n in notes)


def test_wrong_region_named_location():
    ann = LocationAnnotation(
        card_id="base1-43",
        primary_location_name="Eterna Forest",
        primary_region=None,
        location_category="forest",
        confidence=0.85,
        evidence_sources=["art"],
        is_abstract_background=False,
        reasoning="Forest art",
    )
    locations = [{"display_name": "Eterna Forest", "region": None, "category": "forest"}]
    fixed, notes = correct_annotation(ann, "Kanto", locations)
    assert fixed.primary_location_name == "Generic Kanto Forest"
    assert fixed.primary_region == "Kanto"
    assert any("wrong_region_location" in n or "region_mismatch" in n for n in notes)


def test_generic_promoted_to_named_encounter():
    ann = LocationAnnotation(
        card_id="base1-18",
        primary_location_name="Generic Kanto Wilderness",
        primary_region="Kanto",
        location_category="unknown",
        confidence=0.72,
        evidence_sources=["art"],
        is_abstract_background=False,
        reasoning="Generic water scene",
    )
    encounters = [
        "Safari Zone Middle",
        "Safari Zone 1 East",
        "Route 10",
    ]
    fixed, notes = correct_annotation(ann, "Kanto", [], encounters_in_set_region=encounters)
    assert fixed.primary_location_name == "Safari Zone Middle"
    assert any("generic_to_named_encounter" in n for n in notes)


def test_abstract_unchanged():
    ann = LocationAnnotation(
        card_id="base1-1",
        primary_location_name="Abstract/Studio",
        location_category="abstract",
        confidence=1.0,
        is_abstract_background=True,
        reasoning="Studio",
    )
    fixed, notes = correct_annotation(ann, "Kanto", [])
    assert fixed.primary_location_name == "Abstract/Studio"
    assert notes == []
