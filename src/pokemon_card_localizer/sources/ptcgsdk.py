from __future__ import annotations

import functools
import os
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

import pokemontcgsdk
from natsort import natsorted
from pokemontcgsdk import Card

from pokemon_card_localizer.config import DOWNLOAD_WORKERS
from pokemon_card_localizer.pipeline.job_checkpoint import log_progress
from pokemon_card_localizer.sources.http_client import get_http_session
from pokemon_card_localizer.sources.tcg_api import fetch_all_sets, fetch_set_cards

_available_card_sets: dict[str, str] | None = None
_available_card_sets_ordered: list[tuple[str, str, str]] | None = None  # (name, id, release_date)


def init_api(api_key: str) -> None:
    """Configure API key (legacy SDK hook; primary client is tcg_api)."""
    from pokemontcgsdk import RestClient

    RestClient.configure(api_key=api_key)


def get_available_card_set_names_to_ids() -> dict[str, str]:
    global _available_card_sets
    if _available_card_sets is None:
        _available_card_sets = {row["name"]: row["id"] for row in fetch_all_sets()}
    return _available_card_sets


def get_sets_ordered_by_release() -> list[tuple[str, str, str]]:
    """Return (set_name, set_id, release_date) sorted oldest-first."""
    global _available_card_sets_ordered
    if _available_card_sets_ordered is None:
        _available_card_sets_ordered = sorted(
            [(s["name"], s["id"], s.get("releaseDate") or "") for s in fetch_all_sets()],
            key=lambda row: row[2],
        )
    return _available_card_sets_ordered


def get_first_n_set_names(n: int) -> list[str]:
    return [name for name, _, _ in get_sets_ordered_by_release()[:n]]


def set_prefix_from_name(set_name: str) -> str:
    return set_name.lower().replace(" ", "_")


def query_set_cards(set_name: str) -> list[dict[str, Any]]:
    """Fetch all cards in a set via raw API (avoids SDK dacite errors on new fields)."""
    if set_name not in get_available_card_set_names_to_ids():
        raise ValueError(f"Card set name not found: {set_name}")
    set_id = get_available_card_set_names_to_ids()[set_name]
    cards = fetch_set_cards(set_id)
    card_numbers = natsorted([str(card.get("number", "")) for card in cards])
    cards.sort(key=lambda card: card_numbers.index(str(card.get("number", ""))))
    return cards


def _card_image_url(card: Card | dict[str, Any]) -> str | None:
    if isinstance(card, dict):
        return (card.get("images") or {}).get("large")
    if card.images:
        return card.images.large
    return None


def _card_id(card: Card | dict[str, Any]) -> str:
    return card["id"] if isinstance(card, dict) else card.id


def _download_card_image(out_path: Path, num_trials: int, card: Card | dict[str, Any]) -> tuple[str, bool, bool]:
    """Returns (card_id, success, from_cache)."""
    url = _card_image_url(card)
    card_id = _card_id(card)
    if not url:
        return card_id, False, False
    file_name = os.path.basename(url)
    outfile = out_path / file_name
    if outfile.exists() and outfile.stat().st_size > 0:
        return card_id, True, True
    for trial_num in range(num_trials):
        try:
            response = get_http_session().get(url, timeout=30)
            response.raise_for_status()
            outfile.write_bytes(response.content)
            return card_id, True, False
        except Exception:
            if trial_num == num_trials - 1:
                traceback.print_exc()
    return card_id, False, False


def download_card_images(
    cards: list[Card | dict[str, Any]],
    out_path: Path,
    num_trials: int = 10,
    max_workers: int | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, bool]:
    workers = max_workers if max_workers is not None else DOWNLOAD_WORKERS
    out_path.mkdir(parents=True, exist_ok=True)
    results: dict[str, bool] = {}
    download_func = functools.partial(_download_card_image, out_path, num_trials)
    total = len(cards)
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(download_func, card): card for card in cards}
        for future in as_completed(futures):
            card_id, ok, _cached = future.result()
            results[card_id] = ok
            done += 1
            if on_progress:
                on_progress(done, total)
    return results


def download_card_images_with_stats(
    cards: list[Card | dict[str, Any]],
    out_path: Path,
    num_trials: int = 10,
    max_workers: int | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[dict[str, bool], dict[str, int]]:
    """Download images; skip files already on disk. Returns (results, stats)."""
    workers = max_workers if max_workers is not None else DOWNLOAD_WORKERS
    out_path.mkdir(parents=True, exist_ok=True)
    results: dict[str, bool] = {}
    stats = {"cached": 0, "downloaded": 0, "failed": 0}
    download_func = functools.partial(_download_card_image, out_path, num_trials)
    total = len(cards)
    done = 0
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
            done += 1
            if on_progress and (done == total or done % 25 == 0):
                on_progress(done, total)
    return results, stats


def image_path_for_card(
    card: Card | dict[str, Any], set_name: str, images_root: Path
) -> Path | None:
    url = _card_image_url(card)
    if not url:
        return None
    prefix = set_prefix_from_name(set_name)
    return images_root / prefix / os.path.basename(url)
