import json

from pokemon_card_localizer.models import CardRecord, CardStatus, LocationAnnotation
from pokemon_card_localizer.pipeline.batch_builder import BatchBuilder, inline_json_schema


def test_uppercase_schema_types():
    schema = {"type": "object", "properties": {"name": {"type": "string"}}}
    out = BatchBuilder._uppercase_schema_types(schema)
    assert out["type"] == "OBJECT"
    assert out["properties"]["name"]["type"] == "STRING"


def test_inline_json_schema_removes_refs():
    schema = LocationAnnotation.model_json_schema()
    assert "$ref" in json.dumps(schema)
    inlined = inline_json_schema(schema)
    dumped = json.dumps(inlined)
    assert "$ref" not in dumped
    assert "game_comparison" in dumped


def test_chunk_cards():
    cards = [
        CardRecord(id=f"c{i}", name=f"Card {i}", number=str(i), set_id="s", set_name="Base")
        for i in range(5)
    ]
    builder = BatchBuilder(None, None, "sys", "user {context_json}")  # type: ignore[arg-type]
    chunks = builder.chunk_cards(cards, 2)
    assert len(chunks) == 3
    assert [len(c) for c in chunks] == [2, 2, 1]


def test_build_request_line_uses_file_data():
    builder = BatchBuilder(None, None, "system", "ctx: {context_json}")  # type: ignore[arg-type]
    builder._response_schema_json = {"type": "OBJECT"}
    card = CardRecord(
        id="base1-1",
        name="Alakazam",
        number="1",
        set_id="base1",
        set_name="Base",
        status=CardStatus.IMAGE_DOWNLOADED,
    )
    line = builder._build_request_line(card, "https://example.com/file", "image/jpeg", "{}")
    parts = line["request"]["contents"][0]["parts"]
    assert parts[0]["text"] == "ctx: {}"
    assert parts[1]["file_data"]["file_uri"] == "https://example.com/file"
    assert "inline_data" not in json.dumps(line)
