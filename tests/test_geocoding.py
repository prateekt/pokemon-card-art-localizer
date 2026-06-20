from pokemon_card_localizer.pipeline.geocoding import resolve_coordinates


def test_resolve_named_location():
    lat, lon, source = resolve_coordinates("Viridian Forest", "Kanto", "named")
    assert lat is not None
    assert lon is not None
    assert source == "gazetteer"


def test_resolve_generic_uses_region_centroid():
    lat, lon, source = resolve_coordinates("Generic Kanto Forest", "Kanto", "generic")
    assert lat is not None
    assert lon is not None
    assert source == "region_centroid"


def test_resolve_floor_variant():
    lat, lon, source = resolve_coordinates("Cerulean Cave B1F", "Kanto", "named")
    assert lat is not None
    assert source == "gazetteer"
