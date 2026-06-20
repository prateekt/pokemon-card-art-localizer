from pokemon_card_localizer.models import AlternateLocation, LocationAnnotation


def test_location_annotation_schema():
    ann = LocationAnnotation(
        card_id="sv3-125",
        primary_location_name="Mt Chimney",
        primary_region="Hoenn",
        location_category="mountain",
        confidence=0.82,
        evidence_sources=["art", "habitat"],
        visual_cues=["volcanic peaks", "orange sky"],
        alternate_locations=[
            AlternateLocation(location_name="Route 112", region="Hoenn", confidence=0.4)
        ],
        is_abstract_background=False,
        reasoning="Background shows volcanic terrain consistent with Hoenn.",
    )
    assert ann.card_id == "sv3-125"
    assert ann.confidence == 0.82


def test_location_annotation_roundtrip_json():
    ann = LocationAnnotation(
        card_id="base1-4",
        primary_location_name="Unknown",
        location_category="unknown",
        confidence=0.3,
    )
    restored = LocationAnnotation.model_validate_json(ann.model_dump_json())
    assert restored.card_id == ann.card_id
