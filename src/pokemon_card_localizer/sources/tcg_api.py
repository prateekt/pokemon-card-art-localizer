from __future__ import annotations

import os
import time
from typing import Any

from pokemon_card_localizer.sources.http_client import get_http_session

API_BASE = "https://api.pokemontcg.io/v2"
DEFAULT_TIMEOUT = 60
MAX_ATTEMPTS = 5


def _api_key() -> str | None:
    from pokemon_card_localizer.config import POKEMONTCG_IO_API_KEY

    return POKEMONTCG_IO_API_KEY or os.getenv("POKEMONTCG_IO_API_KEY")


def tcg_api_get(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    max_attempts: int = MAX_ATTEMPTS,
) -> dict[str, Any]:
    """GET pokemontcg.io v2 with timeout, retries, and API key."""
    url = path if path.startswith("http") else f"{API_BASE}/{path.lstrip('/')}"
    session = get_http_session()
    headers: dict[str, str] = {}
    key = _api_key()
    if key:
        headers["X-Api-Key"] = key

    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = session.get(url, params=params or {}, headers=headers, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            last_error = exc
            if attempt >= max_attempts:
                break
            delay = min(2**attempt, 30)
            time.sleep(delay)
    raise RuntimeError(f"TCG API request failed after {max_attempts} attempts: {url}") from last_error


def fetch_all_sets(*, timeout: int = DEFAULT_TIMEOUT) -> list[dict[str, Any]]:
    sets: list[dict[str, Any]] = []
    page = 1
    page_size = 250
    while True:
        data = tcg_api_get("sets", {"page": page, "pageSize": page_size}, timeout=timeout)
        batch = data.get("data") or []
        sets.extend(batch)
        total = data.get("totalCount", len(sets))
        if len(sets) >= total or not batch:
            break
        page += 1
    return sets


def fetch_set_cards(set_id: str, *, timeout: int = DEFAULT_TIMEOUT) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    page = 1
    page_size = 250
    while True:
        data = tcg_api_get(
            "cards",
            {"q": f'set.id:"{set_id}"', "page": page, "pageSize": page_size},
            timeout=timeout,
        )
        batch = data.get("data") or []
        cards.extend(batch)
        total = data.get("totalCount", len(cards))
        if len(cards) >= total or not batch:
            break
        page += 1
    return cards
