from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from pokemon_card_localizer.sources import tcg_api


def test_tcg_api_get_retries_then_succeeds():
    session = MagicMock()
    fail = MagicMock()
    fail.raise_for_status.side_effect = ConnectionError("timeout")
    ok = MagicMock()
    ok.raise_for_status.return_value = None
    ok.json.return_value = {"data": [{"id": "base1"}]}
    session.get.side_effect = [fail, ok]

    with patch("pokemon_card_localizer.sources.tcg_api.get_http_session", return_value=session):
        with patch("pokemon_card_localizer.sources.tcg_api.time.sleep"):
            result = tcg_api.tcg_api_get("sets", {"page": 1})

    assert result["data"][0]["id"] == "base1"
    assert session.get.call_count == 2


def test_fetch_set_cards_paginates():
    pages = [
        {"data": [{"id": "a"}], "totalCount": 2},
        {"data": [{"id": "b"}], "totalCount": 2},
    ]

    with patch("pokemon_card_localizer.sources.tcg_api.tcg_api_get", side_effect=pages):
        cards = tcg_api.fetch_set_cards("base1")

    assert [c["id"] for c in cards] == ["a", "b"]
