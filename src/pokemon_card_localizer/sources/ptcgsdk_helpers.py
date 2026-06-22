from __future__ import annotations

import json
import os
from typing import Any

from pokemontcgsdk import Card


def card_to_dict(card: Card) -> dict[str, Any]:
    return json.loads(json.dumps(card, default=lambda o: o.__dict__))


def card_from_sdk(card: Card | dict[str, Any], image_path: str | None = None) -> "CardRecord":
    from pokemon_card_localizer.models import CardRecord, CardStatus

    data = card if isinstance(card, dict) else card_to_dict(card)
    set_data = data.get("set") or {}
    images = data.get("images") or {}
    return CardRecord(
        id=data["id"],
        name=data.get("name", ""),
        number=str(data.get("number", "")),
        set_id=set_data.get("id", ""),
        set_name=set_data.get("name", ""),
        set_series=set_data.get("series"),
        artist=data.get("artist"),
        rarity=data.get("rarity"),
        supertype=data.get("supertype"),
        subtypes=data.get("subtypes") or [],
        national_pokedex_numbers=data.get("nationalPokedexNumbers") or [],
        flavor_text=data.get("flavorText"),
        image_large_url=images.get("large"),
        image_small_url=images.get("small"),
        image_path=image_path,
        status=CardStatus.INGESTED,
        card_json=data,
    )
