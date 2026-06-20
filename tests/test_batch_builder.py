from pokemon_card_localizer.pipeline.batch_builder import BatchBuilder


def test_uppercase_schema_types():
    schema = {"type": "object", "properties": {"name": {"type": "string"}}}
    out = BatchBuilder._uppercase_schema_types(schema)
    assert out["type"] == "OBJECT"
    assert out["properties"]["name"]["type"] == "STRING"
