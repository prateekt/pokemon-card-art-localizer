from __future__ import annotations

from pokemon_card_localizer.config import CARD_IMAGES_DIR, POKEMONTCG_IO_API_KEY
from pokemon_card_localizer.models import CardStatus
from pokemon_card_localizer.sources.catalog_store import CatalogStore
from pokemon_card_localizer.sources.ptcgsdk import (
    download_card_images_with_stats,
    get_available_card_set_names_to_ids,
    get_first_n_set_names,
    image_path_for_card,
    init_api,
    query_set_cards,
    set_prefix_from_name,
)
from pokemon_card_localizer.sources.ptcgsdk_helpers import card_from_sdk


class CatalogAgent:
    def __init__(self, store: CatalogStore | None = None) -> None:
        self.store = store or CatalogStore()
        if not POKEMONTCG_IO_API_KEY:
            raise ValueError("POKEMONTCG_IO_API_KEY is required for ingest")
        init_api(POKEMONTCG_IO_API_KEY)

    def ingest_set(self, set_name: str, download_images: bool = True, force: bool = False) -> dict[str, int]:
        set_map = get_available_card_set_names_to_ids()
        if set_name not in set_map:
            raise ValueError(f"Unknown set: {set_name}")
        set_id = set_map[set_name]
        if not force and self.store.is_set_complete(set_id):
            print(f"Skipping complete set: {set_name}")
            return {
                "skipped": 1,
                "cards": 0,
                "images_ok": 0,
                "images_failed": 0,
                "images_cached": 0,
                "images_downloaded": 0,
            }

        print(f"{set_name}: querying cards...")
        cards = query_set_cards(set_name)
        if not cards:
            return {
                "skipped": 0,
                "cards": 0,
                "images_ok": 0,
                "images_failed": 0,
                "images_cached": 0,
                "images_downloaded": 0,
            }

        set_series = cards[0].set.series if cards[0].set else None
        self.store.upsert_set(set_id, set_name, set_series)

        images_ok = 0
        images_failed = 0
        images_cached = 0
        images_downloaded = 0
        out_path = CARD_IMAGES_DIR / set_prefix_from_name(set_name)
        download_results: dict[str, bool] = {}

        if download_images:
            print(f"{set_name}: downloading images (skipping files already on disk)...")
            download_results, dl_stats = download_card_images_with_stats(cards=cards, out_path=out_path)
            images_cached = dl_stats["cached"]
            images_downloaded = dl_stats["downloaded"]

        for card in cards:
            img_path = image_path_for_card(card, set_name, CARD_IMAGES_DIR)
            img_path_str = str(img_path) if img_path else None
            record = card_from_sdk(card, image_path=img_path_str)
            if download_images:
                ok = download_results.get(card.id, False)
                if ok:
                    record.status = CardStatus.IMAGE_DOWNLOADED
                    images_ok += 1
                else:
                    record.status = CardStatus.IMAGE_FAILED
                    images_failed += 1
                    self.store.queue_download_failure(card.id, "download failed")
            self.store.upsert_card(record)

        self.store.mark_set_ingest_complete(set_id)
        if download_images:
            self.store.mark_set_images_complete(set_id)

        print(
            f"{set_name}: {len(cards)} cards, "
            f"{images_ok} images ok ({images_cached} cached, {images_downloaded} new), "
            f"{images_failed} failed"
        )
        return {
            "skipped": 0,
            "cards": len(cards),
            "images_ok": images_ok,
            "images_failed": images_failed,
            "images_cached": images_cached,
            "images_downloaded": images_downloaded,
        }

    def ingest_first_n_sets(
        self, n: int, download_images: bool = True, force: bool = False
    ) -> dict[str, int | list[str]]:
        set_names = get_first_n_set_names(n)
        totals: dict[str, int | list[str]] = {
            "sets": 0,
            "cards": 0,
            "images_ok": 0,
            "images_failed": 0,
            "images_cached": 0,
            "images_downloaded": 0,
            "skipped_sets": 0,
            "set_names": set_names,
        }
        for set_name in set_names:
            result = self.ingest_set(
                set_name=set_name,
                download_images=download_images,
                force=force,
            )
            totals["sets"] = int(totals["sets"]) + 1  # type: ignore[assignment]
            for key in ("cards", "images_ok", "images_failed", "images_cached", "images_downloaded"):
                totals[key] = int(totals[key]) + int(result.get(key, 0))  # type: ignore[assignment]
            totals["skipped_sets"] = int(totals["skipped_sets"]) + int(result["skipped"])  # type: ignore[assignment]
        return totals

    def ingest_all_english(self, download_images: bool = True, force: bool = False) -> dict[str, int]:
        totals = {
            "sets": 0,
            "cards": 0,
            "images_ok": 0,
            "images_failed": 0,
            "images_cached": 0,
            "images_downloaded": 0,
            "skipped_sets": 0,
        }
        set_names = sorted(get_available_card_set_names_to_ids().keys())
        total_sets = len(set_names)
        for idx, set_name in enumerate(set_names, start=1):
            print(f"[{idx}/{total_sets}] {set_name}")
            result = self.ingest_set(
                set_name=set_name,
                download_images=download_images,
                force=force,
            )
            totals["sets"] += 1
            totals["cards"] += result["cards"]
            totals["images_ok"] += result["images_ok"]
            totals["images_failed"] += result["images_failed"]
            totals["images_cached"] += result.get("images_cached", 0)
            totals["images_downloaded"] += result.get("images_downloaded", 0)
            totals["skipped_sets"] += result["skipped"]
        return totals
