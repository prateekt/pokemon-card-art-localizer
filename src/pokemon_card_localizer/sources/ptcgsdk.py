from __future__ import annotations

import functools
import os
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pokemontcgsdk
from natsort import natsorted
from pokemontcgsdk import Card, RestClient

from pokemon_card_localizer.config import DOWNLOAD_WORKERS
from pokemon_card_localizer.sources.http_client import get_http_session

_available_card_sets: dict[str, str] | None = None
_available_card_sets_ordered: list[tuple[str, str, str]] | None = None  # (name, id, release_date)


def init_api(api_key: str) -> None:
    RestClient.configure(api_key=api_key)


def get_available_card_set_names_to_ids() -> dict[str, str]:
    global _available_card_sets
    if _available_card_sets is None:
        _available_card_sets = {
            card_set.name: card_set.id for card_set in pokemontcgsdk.Set.all()
        }
    return _available_card_sets


def get_sets_ordered_by_release() -> list[tuple[str, str, str]]:
    """Return (set_name, set_id, release_date) sorted oldest-first."""
    global _available_card_sets_ordered
    if _available_card_sets_ordered is None:
        sets = pokemontcgsdk.Set.all()
        _available_card_sets_ordered = sorted(
            [(s.name, s.id, s.releaseDate or "") for s in sets],
            key=lambda row: row[2],
        )
    return _available_card_sets_ordered


def get_first_n_set_names(n: int) -> list[str]:
    return [name for name, _, _ in get_sets_ordered_by_release()[:n]]


def set_prefix_from_name(set_name: str) -> str:
    return set_name.lower().replace(" ", "_")


def query_set_cards(set_name: str) -> list[Card]:
    if set_name not in get_available_card_set_names_to_ids():
        raise ValueError(f"Card set name not found: {set_name}")
    set_id = get_available_card_set_names_to_ids()[set_name]
    cards = Card.where(q=f'set.id:"{set_id}"')
    card_numbers = natsorted([card.number for card in cards])
    cards.sort(key=lambda card: card_numbers.index(card.number))
    return cards


def _download_card_image(out_path: Path, num_trials: int, card: Card) -> tuple[str, bool, bool]:
    """Returns (card_id, success, from_cache)."""
    url = card.images.large
    if not url:
        return card.id, False, False
    file_name = os.path.basename(url)
    outfile = out_path / file_name
    if outfile.exists() and outfile.stat().st_size > 0:
        return card.id, True, True
    for trial_num in range(num_trials):
        try:
            response = get_http_session().get(url, timeout=30)
            response.raise_for_status()
            outfile.write_bytes(response.content)
            return card.id, True, False
        except Exception:
            if trial_num == num_trials - 1:
                traceback.print_exc()
    return card.id, False, False


def download_card_images(
    cards: list[Card],
    out_path: Path,
    num_trials: int = 10,
    max_workers: int | None = None,
) -> dict[str, bool]:
    workers = max_workers if max_workers is not None else DOWNLOAD_WORKERS
    out_path.mkdir(parents=True, exist_ok=True)
    results: dict[str, bool] = {}
    download_func = functools.partial(_download_card_image, out_path, num_trials)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(download_func, card): card for card in cards}
        for future in as_completed(futures):
            card_id, ok, _cached = future.result()
            results[card_id] = ok
    return results


def download_card_images_with_stats(
    cards: list[Card],
    out_path: Path,
    num_trials: int = 10,
    max_workers: int | None = None,
) -> tuple[dict[str, bool], dict[str, int]]:
    """Download images; skip files already on disk. Returns (results, stats)."""
    workers = max_workers if max_workers is not None else DOWNLOAD_WORKERS
    out_path.mkdir(parents=True, exist_ok=True)
    results: dict[str, bool] = {}
    stats = {"cached": 0, "downloaded": 0, "failed": 0}
    download_func = functools.partial(_download_card_image, out_path, num_trials)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(download_func, card): card for card in cards}
        for future in as_completed(futures):
            card_id, ok, cached = future.result()
            results[card_id] = ok
            if ok:
                if cached:
                    stats["cached"] += 1
                else:
                    stats["downloaded"] += 1
            else:
                stats["failed"] += 1
    return results, stats


def image_path_for_card(card: Card, set_name: str, images_root: Path) -> Path | None:
    if not card.images or not card.images.large:
        return None
    prefix = set_prefix_from_name(set_name)
    return images_root / prefix / os.path.basename(card.images.large)
