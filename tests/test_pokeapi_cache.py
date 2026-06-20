from pokemon_card_localizer.sources.pokeapi_cache import PokeAPICache


def test_parse_location_region_from_dict():
    region_map = {4: "sinnoh"}
    assert PokeAPICache._parse_location_region({"name": "sinnoh"}, region_map) == "Sinnoh"


def test_parse_location_region_from_id():
    region_map = {1: "kanto"}
    assert PokeAPICache._parse_location_region(1, region_map) == "Kanto"
