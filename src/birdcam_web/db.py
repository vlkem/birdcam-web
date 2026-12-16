from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from birdcam_web.species import get_species_info


class EventDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    event_date TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'auto',
                    species_key TEXT,
                    species_ru TEXT,
                    species_en TEXT,
                    confidence REAL,
                    snapshot_file TEXT,
                    video_file TEXT,
                    size_bytes INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS push_subscriptions (
                    endpoint TEXT PRIMARY KEY,
                    p256dh TEXT NOT NULL,
                    auth TEXT NOT NULL,
                    lang TEXT NOT NULL DEFAULT 'ru',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_date
                    ON events(event_date DESC, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_events_species
                    ON events(species_key);
                """
            )

    def add_event(
        self,
        *,
        source: str = "auto",
        species_key: str | None = None,
        confidence: float | None = None,
        snapshot_file: str | None = None,
        video_file: str | None = None,
        size_bytes: int = 0,
        created_at: datetime | None = None,
    ) -> dict[str, Any]:
        now = created_at or datetime.now().astimezone()
        iso_ts = now.isoformat(timespec="seconds")
        event_date = now.strftime("%Y-%m-%d")

        species_ru: str | None = None
        species_en: str | None = None
        if species_key:
            info = get_species_info(species_key)
            species_ru = info["name_ru"]
            species_en = info["name_en"]

        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO events (
                    created_at, event_date, source, species_key,
                    species_ru, species_en, confidence,
                    snapshot_file, video_file, size_bytes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iso_ts,
                    event_date,
                    source,
                    species_key,
                    species_ru,
                    species_en,
                    confidence,
                    snapshot_file,
                    video_file,
                    size_bytes,
                ),
            )
            event_id = cursor.lastrowid
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()

        return self._format_event_row(row)

    def list_events(
        self,
        *,
        event_date: str | None = None,
        species_key: str | None = None,
        source: str | None = "auto",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if source:
            clauses.append("source = ?")
            params.append(source)
        if event_date:
            clauses.append("event_date = ?")
            params.append(event_date)
        if species_key:
            clauses.append("species_key = ?")
            params.append(species_key)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)

        query = f"""
            SELECT * FROM events
            {where_sql}
            ORDER BY created_at DESC, id DESC
            LIMIT ?
        """
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        return [self._format_event_row(r) for r in rows]

    def list_event_dates(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT event_date
                FROM events
                WHERE source = 'auto'
                ORDER BY event_date DESC
                LIMIT 60
                """
            ).fetchall()
        return [str(r["event_date"]) for r in rows]

    def get_bird_album(self) -> list[dict[str, Any]]:
        query = """
            SELECT
                e.species_key,
                COUNT(*) AS visits_count,
                MIN(e.created_at) AS first_seen,
                MAX(e.created_at) AS last_seen,
                (
                    SELECT e2.snapshot_file
                    FROM events e2
                    WHERE e2.species_key = e.species_key
                      AND e2.snapshot_file IS NOT NULL
                    ORDER BY COALESCE(e2.confidence, 0) DESC, e2.created_at DESC
                    LIMIT 1
                ) AS cover_snapshot
            FROM events e
            WHERE e.species_key IS NOT NULL
            GROUP BY e.species_key
            ORDER BY visits_count DESC, last_seen DESC
        """
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()

        album: list[dict[str, Any]] = []
        for r in rows:
            key = str(r["species_key"])
            info = get_species_info(key)
            cover = r["cover_snapshot"]
            album.append(
                {
                    "species_key": key,
                    "name_ru": info["name_ru"],
                    "name_en": info["name_en"],
                    "diet_ru": info["diet_ru"],
                    "diet_en": info["diet_en"],
                    "fact_ru": info["fact_ru"],
                    "fact_en": info["fact_en"],
                    "visits_count": int(r["visits_count"]),
                    "first_seen": r["first_seen"],
                    "last_seen": r["last_seen"],
                    "cover_url": f"/api/media/snapshots/{cover}" if cover else None,
                }
            )
        return album

    def unlink_media_file(self, filename: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET snapshot_file = NULL WHERE snapshot_file = ?",
                (filename,),
            )
            conn.execute(
                "UPDATE events SET video_file = NULL WHERE video_file = ?",
                (filename,),
            )
            conn.execute("DELETE FROM events WHERE snapshot_file IS NULL AND video_file IS NULL")

    def sync_with_disk(self, snapshots_dir: Path, recordings_dir: Path) -> None:
        with self._connect() as conn:
            rows = conn.execute("SELECT id, snapshot_file, video_file FROM events").fetchall()
            for row in rows:
                snap = row["snapshot_file"]
                vid = row["video_file"]
                new_snap = snap if (snap and (snapshots_dir / snap).is_file()) else None
                new_vid = vid if (vid and (recordings_dir / vid).is_file()) else None
                if new_snap != snap or new_vid != vid:
                    conn.execute(
                        "UPDATE events SET snapshot_file = ?, video_file = ? WHERE id = ?",
                        (new_snap, new_vid, row["id"]),
                    )
            conn.execute("DELETE FROM events WHERE snapshot_file IS NULL AND video_file IS NULL")

    def upsert_push_subscription(
        self,
        *,
        endpoint: str,
        p256dh: str,
        auth: str,
        lang: str = "ru",
    ) -> None:
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO push_subscriptions (endpoint, p256dh, auth, lang, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(endpoint) DO UPDATE SET
                    p256dh = excluded.p256dh,
                    auth = excluded.auth,
                    lang = excluded.lang
                """,
                (endpoint, p256dh, auth, lang, now),
            )

    def remove_push_subscription(self, endpoint: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM push_subscriptions WHERE endpoint = ?",
                (endpoint,),
            )

    def list_push_subscriptions(self) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT endpoint, p256dh, auth, lang FROM push_subscriptions").fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _format_event_row(row: sqlite3.Row) -> dict[str, Any]:
        snap = row["snapshot_file"]
        vid = row["video_file"]
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "event_date": row["event_date"],
            "source": row["source"],
            "species_key": row["species_key"],
            "species_ru": row["species_ru"],
            "species_en": row["species_en"],
            "confidence": row["confidence"],
            "snapshot_file": snap,
            "video_file": vid,
            "snapshot_url": f"/api/media/snapshots/{snap}" if snap else None,
            "video_url": f"/api/media/recordings/{vid}" if vid else None,
            "size_bytes": row["size_bytes"],
        }
