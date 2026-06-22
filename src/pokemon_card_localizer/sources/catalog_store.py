from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from pokemon_card_localizer.config import DB_PATH, ensure_data_dirs
from pokemon_card_localizer.models import CardRecord, CardStatus
from pokemon_card_localizer.sources.ptcgsdk_helpers import card_from_sdk


class CatalogStore:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        ensure_data_dirs()
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sets (
                    set_id TEXT PRIMARY KEY,
                    set_name TEXT NOT NULL,
                    set_series TEXT,
                    ingest_complete INTEGER DEFAULT 0,
                    images_complete INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS cards (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    number TEXT,
                    set_id TEXT NOT NULL,
                    set_name TEXT NOT NULL,
                    set_series TEXT,
                    artist TEXT,
                    rarity TEXT,
                    supertype TEXT,
                    subtypes_json TEXT,
                    pokedex_json TEXT,
                    flavor_text TEXT,
                    image_large_url TEXT,
                    image_small_url TEXT,
                    image_path TEXT,
                    status TEXT DEFAULT 'pending',
                    card_json TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS download_queue (
                    card_id TEXT PRIMARY KEY,
                    attempts INTEGER DEFAULT 0,
                    last_error TEXT
                );
                CREATE TABLE IF NOT EXISTS vision_results (
                    card_id TEXT PRIMARY KEY,
                    raw_response TEXT,
                    annotation_json TEXT,
                    status TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS merged_annotations (
                    card_id TEXT PRIMARY KEY,
                    annotation_json TEXT,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS job_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_type TEXT,
                    job_ref TEXT,
                    status TEXT,
                    metadata_json TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_cards_status ON cards(status);
                CREATE INDEX IF NOT EXISTS idx_cards_set_name ON cards(set_name);
                CREATE INDEX IF NOT EXISTS idx_vision_results_status ON vision_results(status);
                CREATE TABLE IF NOT EXISTS gemini_file_cache (
                    cache_key TEXT PRIMARY KEY,
                    image_path TEXT NOT NULL,
                    file_uri TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_gemini_file_cache_path ON gemini_file_cache(image_path);
                """
            )

    def upsert_set(self, set_id: str, set_name: str, set_series: str | None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sets (set_id, set_name, set_series)
                VALUES (?, ?, ?)
                ON CONFLICT(set_id) DO UPDATE SET
                    set_name=excluded.set_name,
                    set_series=excluded.set_series
                """,
                (set_id, set_name, set_series),
            )

    def mark_set_ingest_complete(self, set_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE sets SET ingest_complete = 1 WHERE set_id = ?",
                (set_id,),
            )

    def mark_set_images_complete(self, set_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE sets SET images_complete = 1 WHERE set_id = ?",
                (set_id,),
            )

    def is_set_complete(self, set_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT ingest_complete, images_complete FROM sets WHERE set_id = ?",
                (set_id,),
            ).fetchone()
            return bool(row and row["ingest_complete"] and row["images_complete"])

    def upsert_card(self, record: CardRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cards (
                    id, name, number, set_id, set_name, set_series,
                    artist, rarity, supertype, subtypes_json, pokedex_json,
                    flavor_text, image_large_url, image_small_url, image_path,
                    status, card_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    number=excluded.number,
                    set_id=excluded.set_id,
                    set_name=excluded.set_name,
                    set_series=excluded.set_series,
                    artist=excluded.artist,
                    rarity=excluded.rarity,
                    supertype=excluded.supertype,
                    subtypes_json=excluded.subtypes_json,
                    pokedex_json=excluded.pokedex_json,
                    flavor_text=excluded.flavor_text,
                    image_large_url=excluded.image_large_url,
                    image_small_url=excluded.image_small_url,
                    image_path=excluded.image_path,
                    status=excluded.status,
                    card_json=excluded.card_json,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    record.id,
                    record.name,
                    record.number,
                    record.set_id,
                    record.set_name,
                    record.set_series,
                    record.artist,
                    record.rarity,
                    record.supertype,
                    json.dumps(record.subtypes),
                    json.dumps(record.national_pokedex_numbers),
                    record.flavor_text,
                    record.image_large_url,
                    record.image_small_url,
                    record.image_path,
                    record.status.value,
                    json.dumps(record.card_json),
                ),
            )

    def update_card_status(
        self, card_id: str, status: CardStatus, image_path: str | None = None
    ) -> None:
        with self._connect() as conn:
            if image_path:
                conn.execute(
                    "UPDATE cards SET status = ?, image_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (status.value, image_path, card_id),
                )
            else:
                conn.execute(
                    "UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (status.value, card_id),
                )

    def queue_download_failure(self, card_id: str, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO download_queue (card_id, attempts, last_error)
                VALUES (?, 1, ?)
                ON CONFLICT(card_id) DO UPDATE SET
                    attempts = attempts + 1,
                    last_error = excluded.last_error
                """,
                (card_id, error),
            )

    def get_vision_annotation(self, card_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT annotation_json FROM vision_results WHERE card_id = ? AND status = 'done'",
                (card_id,),
            ).fetchone()
        return row["annotation_json"] if row else None

    def has_successful_vision(self, card_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM vision_results WHERE card_id = ?",
                (card_id,),
            ).fetchone()
        return bool(row and row["status"] == "done")

    def get_cards_pending_annotation(
        self,
        set_name: str | None = None,
        limit: int | None = None,
    ) -> list[CardRecord]:
        query = """
            SELECT c.* FROM cards c
            LEFT JOIN vision_results v ON v.card_id = c.id AND v.status = 'done'
            WHERE c.image_path IS NOT NULL
              AND v.card_id IS NULL
              AND c.status IN (?, ?)
        """
        params: list[Any] = [
            CardStatus.IMAGE_DOWNLOADED.value,
            CardStatus.BATCHED.value,
        ]
        active_batch_ids = self.get_active_batch_card_ids()
        if active_batch_ids:
            placeholders = ",".join("?" for _ in active_batch_ids)
            query += f" AND c.id NOT IN ({placeholders})"
            params.extend(sorted(active_batch_ids))
        if set_name:
            query += " AND c.set_name = ?"
            params.append(set_name)
        query += " ORDER BY c.set_name, c.number"
        if limit:
            query += f" LIMIT {int(limit)}"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_cards(
        self,
        set_name: str | None = None,
        status: CardStatus | None = None,
        limit: int | None = None,
    ) -> list[CardRecord]:
        query = "SELECT * FROM cards WHERE 1=1"
        params: list[Any] = []
        if set_name:
            query += " AND set_name = ?"
            params.append(set_name)
        if status:
            query += " AND status = ?"
            params.append(status.value)
        query += " ORDER BY set_name, number"
        if limit:
            query += f" LIMIT {int(limit)}"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_card(self, card_id: str) -> CardRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        return self._row_to_record(row) if row else None

    def count_cards(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM cards").fetchone()
        return int(row["c"])

    def count_by_status(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS c FROM cards GROUP BY status"
            ).fetchall()
        return {row["status"]: row["c"] for row in rows}

    def save_vision_result(
        self, card_id: str, raw_response: str, annotation_json: str, status: str
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO vision_results (card_id, raw_response, annotation_json, status, updated_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(card_id) DO UPDATE SET
                    raw_response=excluded.raw_response,
                    annotation_json=excluded.annotation_json,
                    status=excluded.status,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (card_id, raw_response, annotation_json, status),
            )

    def save_merged_annotation(self, card_id: str, annotation_json: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO merged_annotations (card_id, annotation_json, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(card_id) DO UPDATE SET
                    annotation_json=excluded.annotation_json,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (card_id, annotation_json),
            )

    def get_merged_annotations(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM merged_annotations").fetchall()
        results = []
        for row in rows:
            ann = json.loads(row["annotation_json"])
            card = self.get_card(row["card_id"])
            if card:
                ann.update(
                    {
                        "card_id": card.id,
                        "set_id": card.set_id,
                        "set_name": card.set_name,
                        "set_series": card.set_series,
                        "number": card.number,
                        "name": card.name,
                        "artist": card.artist,
                        "rarity": card.rarity,
                        "supertype": card.supertype,
                        "subtypes": card.subtypes,
                        "flavor_text": card.flavor_text,
                        "pokedex_numbers": card.national_pokedex_numbers,
                        "image_path": card.image_path,
                    }
                )
            results.append(ann)
        return results

    def log_job(self, job_type: str, job_ref: str, status: str, metadata: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO job_runs (job_type, job_ref, status, metadata_json)
                VALUES (?, ?, ?, ?)
                """,
                (job_type, job_ref, status, json.dumps(metadata)),
            )

    def get_gemini_file_cache(self, cache_key: str) -> dict[str, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT file_uri, mime_type, image_path FROM gemini_file_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if not row:
            return None
        return {
            "file_uri": row["file_uri"],
            "mime_type": row["mime_type"],
            "image_path": row["image_path"],
        }

    def save_gemini_file_cache(
        self, cache_key: str, image_path: str, file_uri: str, mime_type: str
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gemini_file_cache (cache_key, image_path, file_uri, mime_type, updated_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(cache_key) DO UPDATE SET
                    image_path=excluded.image_path,
                    file_uri=excluded.file_uri,
                    mime_type=excluded.mime_type,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (cache_key, image_path, file_uri, mime_type),
            )

    def clear_annotations_for_reannotation(self, set_names: list[str] | None = None) -> int:
        """Remove vision/merge results so cards can be batch-annotated again."""
        with self._connect() as conn:
            if set_names:
                placeholders = ",".join("?" for _ in set_names)
                card_rows = conn.execute(
                    f"SELECT id FROM cards WHERE set_name IN ({placeholders})",
                    set_names,
                ).fetchall()
                card_ids = [row["id"] for row in card_rows]
                if not card_ids:
                    return 0
                id_placeholders = ",".join("?" for _ in card_ids)
                conn.execute(
                    f"DELETE FROM vision_results WHERE card_id IN ({id_placeholders})",
                    card_ids,
                )
                conn.execute(
                    f"DELETE FROM merged_annotations WHERE card_id IN ({id_placeholders})",
                    card_ids,
                )
                cur = conn.execute(
                    f"""
                    UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id IN ({id_placeholders})
                    """,
                    [CardStatus.IMAGE_DOWNLOADED.value, *card_ids],
                )
                return cur.rowcount

            conn.execute("DELETE FROM vision_results")
            conn.execute("DELETE FROM merged_annotations")
            cur = conn.execute(
                """
                UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE image_path IS NOT NULL
                """,
                (CardStatus.IMAGE_DOWNLOADED.value,),
            )
            return cur.rowcount

    def get_active_batch_card_ids(self) -> set[str]:
        ids: set[str] = set()
        for job in self.get_incomplete_batch_jobs():
            ids.update(job.get("metadata", {}).get("card_ids", []))
        return ids

    def reset_orphan_batched_cards(self) -> int:
        """Return BATCHED cards without vision results to IMAGE_DOWNLOADED (skip in-flight jobs)."""
        active = self.get_active_batch_card_ids()
        with self._connect() as conn:
            if active:
                placeholders = ",".join("?" for _ in active)
                cur = conn.execute(
                    f"""
                    UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE status = ?
                      AND id NOT IN (
                        SELECT card_id FROM vision_results WHERE status = 'done'
                      )
                      AND id NOT IN ({placeholders})
                    """,
                    [CardStatus.IMAGE_DOWNLOADED.value, CardStatus.BATCHED.value, *sorted(active)],
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE status = ?
                      AND id NOT IN (
                        SELECT card_id FROM vision_results WHERE status = 'done'
                      )
                    """,
                    (CardStatus.IMAGE_DOWNLOADED.value, CardStatus.BATCHED.value),
                )
            return cur.rowcount

    def reset_cards_to_pending(self, card_ids: list[str]) -> int:
        if not card_ids:
            return 0
        placeholders = ",".join("?" for _ in card_ids)
        with self._connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id IN ({placeholders})
                  AND id NOT IN (
                    SELECT card_id FROM vision_results WHERE status = 'done'
                  )
                """,
                [CardStatus.IMAGE_DOWNLOADED.value, *card_ids],
            )
            return cur.rowcount

    def get_incomplete_batch_jobs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT j.job_ref, j.status, j.metadata_json, j.created_at
                FROM job_runs j
                INNER JOIN (
                    SELECT job_ref, MAX(id) AS max_id
                    FROM job_runs
                    WHERE job_type = 'gemini_batch'
                    GROUP BY job_ref
                ) latest ON j.id = latest.max_id
                WHERE j.job_type = 'gemini_batch'
                  AND j.status NOT IN (
                    'JOB_STATE_SUCCEEDED', 'JOB_STATE_FAILED', 'JOB_STATE_CANCELLED'
                  )
                ORDER BY j.id DESC
                """
            ).fetchall()
        return [
            {
                "job_ref": row["job_ref"],
                "status": row["status"],
                "metadata": json.loads(row["metadata_json"] or "{}"),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def update_cards_status(self, card_ids: list[str], status: CardStatus) -> None:
        if not card_ids:
            return
        placeholders = ",".join("?" for _ in card_ids)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE cards SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})",
                [status.value, *card_ids],
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> CardRecord:
        return CardRecord(
            id=row["id"],
            name=row["name"],
            number=row["number"],
            set_id=row["set_id"],
            set_name=row["set_name"],
            set_series=row["set_series"],
            artist=row["artist"],
            rarity=row["rarity"],
            supertype=row["supertype"],
            subtypes=json.loads(row["subtypes_json"] or "[]"),
            national_pokedex_numbers=json.loads(row["pokedex_json"] or "[]"),
            flavor_text=row["flavor_text"],
            image_large_url=row["image_large_url"],
            image_small_url=row["image_small_url"],
            image_path=row["image_path"],
            status=CardStatus(row["status"]),
            card_json=json.loads(row["card_json"] or "{}"),
        )
