from __future__ import annotations

import shutil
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
                CREATE INDEX IF NOT EXISTS idx_events_date
                    ON events(event_date DESC, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_events_species
                    ON events(species_key);

                CREATE TABLE IF NOT EXISTS bird_album (
                    species_key TEXT PRIMARY KEY,
                    visits_count INTEGER NOT NULL DEFAULT 0,
                    best_confidence REAL NOT NULL DEFAULT 0,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    cover_file TEXT
                );

                CREATE TABLE IF NOT EXISTS push_subscriptions (
                    endpoint TEXT PRIMARY KEY,
                    p256dh TEXT NOT NULL,
                    auth TEXT NOT NULL,
                    lang TEXT NOT NULL DEFAULT 'ru',
                    created_at TEXT NOT NULL
                );
                """
            )
            # Backfill bird_album from existing events if empty
            album_count = conn.execute("SELECT COUNT(*) FROM bird_album").fetchone()[0]
            if album_count == 0:
                conn.execute(
                    """
                    INSERT INTO bird_album (
                        species_key, visits_count, best_confidence, first_seen, last_seen
                    )
                    SELECT
                        species_key,
                        COUNT(*),
                        MAX(COALESCE(confidence, 0)),
                        MIN(created_at),
                        MAX(created_at)
                    FROM events
                    WHERE species_key IS NOT NULL
                    GROUP BY species_key
                    """
                )

            cols = {r["name"] for r in conn.execute("PRAGMA table_info(events)").fetchall()}
            if "clean_snapshot_file" not in cols:
                conn.execute("ALTER TABLE events ADD COLUMN clean_snapshot_file TEXT")

    def known_media_filenames(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT snapshot_file, clean_snapshot_file, video_file FROM events").fetchall()
        names: set[str] = set()
        for r in rows:
            for key in ("snapshot_file", "clean_snapshot_file", "video_file"):
                if r[key]:
                    names.add(str(r[key]))
        return names

    def add_event(
        self,
        *,
        source: str = "auto",
        species_key: str | None = None,
        confidence: float | None = None,
        snapshot_file: str | None = None,
        clean_snapshot_file: str | None = None,
        video_file: str | None = None,
        size_bytes: int = 0,
        album_dir: Path | None = None,
        clean_frame_bytes: bytes | None = None,
        created_at: datetime | None = None,
    ) -> dict[str, Any]:
        now = created_at or datetime.now().astimezone()
        iso_ts = now.isoformat(timespec="seconds")
        event_date = now.strftime("%Y-%m-%d")
        conf_val = float(confidence or 0.0)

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
                    snapshot_file, clean_snapshot_file, video_file, size_bytes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    clean_snapshot_file,
                    video_file,
                    size_bytes,
                ),
            )

            event_id = cursor.lastrowid

            if species_key:
                existing = conn.execute(
                    "SELECT best_confidence, cover_file FROM bird_album WHERE species_key = ?",
                    (species_key,),
                ).fetchone()

                cover_filename = f"{species_key}.jpg"
                should_update_cover = False

                if album_dir is not None and clean_frame_bytes is not None:
                    album_dir.mkdir(parents=True, exist_ok=True)
                    cover_path = album_dir / cover_filename
                    if (
                        existing is None
                        or not cover_path.is_file()
                        or conf_val >= float(existing["best_confidence"] or 0.0)
                    ):
                        cover_path.write_bytes(clean_frame_bytes)
                        should_update_cover = True

                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO bird_album (
                            species_key, visits_count, best_confidence,
                            first_seen, last_seen, cover_file
                        )
                        VALUES (?, 1, ?, ?, ?, ?)
                        """,
                        (
                            species_key,
                            conf_val,
                            iso_ts,
                            iso_ts,
                            cover_filename if should_update_cover else None,
                        ),
                    )
                else:
                    new_best = max(float(existing["best_confidence"] or 0.0), conf_val)
                    new_cover = cover_filename if should_update_cover else existing["cover_file"]
                    conn.execute(
                        """
                        UPDATE bird_album
                        SET visits_count = visits_count + 1,
                            best_confidence = ?,
                            last_seen = ?,
                            cover_file = ?
                        WHERE species_key = ?
                        """,
                        (new_best, iso_ts, new_cover, species_key),
                    )

            row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()

        return self._format_event_row(row)

    def update_event_media(
        self,
        event_id: int,
        *,
        confidence: float | None = None,
        snapshot_file: str | None = None,
        clean_snapshot_file: str | None = None,
        video_file: str | None = None,
        added_bytes: int = 0,
    ) -> None:
        with self._connect() as conn:
            if confidence is not None and snapshot_file is not None:
                conn.execute(
                    """
                    UPDATE events
                    SET confidence = ?,
                        snapshot_file = ?,
                        clean_snapshot_file = COALESCE(?, clean_snapshot_file),
                        size_bytes = size_bytes + ?
                    WHERE id = ?
                    """,
                    (confidence, snapshot_file, clean_snapshot_file, added_bytes, event_id),
                )
            if video_file is not None:
                conn.execute(
                    """
                    UPDATE events
                    SET video_file = ?, size_bytes = size_bytes + ?
                    WHERE id = ?
                    """,
                    (video_file, added_bytes, event_id),
                )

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
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM bird_album
                WHERE visits_count > 0
                ORDER BY visits_count DESC, last_seen DESC
                """
            ).fetchall()

        album: list[dict[str, Any]] = []
        for r in rows:
            key = str(r["species_key"])
            info = get_species_info(key)
            cover = r["cover_file"]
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
                    "cover_url": f"/api/media/album/{cover}" if cover else None,
                }
            )
        return album

    def unlink_media_file(
        self,
        filename: str,
        *,
        manual_delete: bool = True,
        album_dir: Path | None = None,
    ) -> None:
        with self._connect() as conn:
            affected = conn.execute(
                """
                SELECT id, species_key
                FROM events
                WHERE snapshot_file = ? OR clean_snapshot_file = ? OR video_file = ?
                """,
                (filename, filename, filename),
            ).fetchall()

            conn.execute(
                "UPDATE events SET snapshot_file = NULL WHERE snapshot_file = ?",
                (filename,),
            )
            conn.execute(
                "UPDATE events SET clean_snapshot_file = NULL WHERE clean_snapshot_file = ?",
                (filename,),
            )
            conn.execute(
                "UPDATE events SET video_file = NULL WHERE video_file = ?",
                (filename,),
            )

            for row in affected:
                rem = conn.execute(
                    "SELECT snapshot_file, clean_snapshot_file, video_file FROM events WHERE id = ?",
                    (row["id"],),
                ).fetchone()
                if (
                    rem
                    and rem["snapshot_file"] is None
                    and rem["clean_snapshot_file"] is None
                    and rem["video_file"] is None
                ):
                    conn.execute("DELETE FROM events WHERE id = ?", (row["id"],))
                    if manual_delete and row["species_key"]:
                        sp_key = str(row["species_key"])
                        conn.execute(
                            """
                            UPDATE bird_album
                            SET visits_count = MAX(0, visits_count - 1)
                            WHERE species_key = ?
                            """,
                            (sp_key,),
                        )
                        cur = conn.execute(
                            "SELECT visits_count, cover_file FROM bird_album WHERE species_key = ?",
                            (sp_key,),
                        ).fetchone()
                        if cur and int(cur["visits_count"]) <= 0:
                            if album_dir and cur["cover_file"]:
                                (album_dir / str(cur["cover_file"])).unlink(missing_ok=True)
                            conn.execute(
                                "DELETE FROM bird_album WHERE species_key = ?",
                                (sp_key,),
                            )

    def sync_with_disk(
        self,
        events_snapshots_dir: Path,
        events_recordings_dir: Path,
        album_dir: Path,
    ) -> None:
        album_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, species_key, snapshot_file, clean_snapshot_file, video_file "
                "FROM events ORDER BY confidence DESC"
            ).fetchall()
            for row in rows:
                snap = row["snapshot_file"]
                clean_snap = row["clean_snapshot_file"]
                vid = row["video_file"]
                snap_path = events_snapshots_dir / snap if snap else None
                clean_path = events_snapshots_dir / clean_snap if clean_snap else None
                new_snap = snap if (snap_path and snap_path.is_file()) else None
                new_clean = clean_snap if (clean_path and clean_path.is_file()) else None
                new_vid = vid if (vid and (events_recordings_dir / vid).is_file()) else None

                best_for_cover = clean_path if new_clean else snap_path
                if best_for_cover and best_for_cover.is_file() and row["species_key"]:
                    cover_name = f"{row['species_key']}.jpg"
                    cover_path = album_dir / cover_name
                    if not cover_path.is_file():
                        shutil.copy2(best_for_cover, cover_path)
                        conn.execute(
                            "UPDATE bird_album SET cover_file = ? WHERE species_key = ?",
                            (cover_name, row["species_key"]),
                        )

                if new_snap != snap or new_clean != clean_snap or new_vid != vid:
                    conn.execute(
                        "UPDATE events SET snapshot_file = ?, clean_snapshot_file = ?, video_file = ? WHERE id = ?",
                        (new_snap, new_clean, new_vid, row["id"]),
                    )
            conn.execute(
                "DELETE FROM events WHERE snapshot_file IS NULL AND clean_snapshot_file IS NULL AND video_file IS NULL"
            )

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
        clean_snap = row["clean_snapshot_file"] if "clean_snapshot_file" in row.keys() else None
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
            "clean_snapshot_file": clean_snap,
            "video_file": vid,
            "snapshot_url": f"/api/media/event_snapshots/{snap}" if snap else None,
            "clean_snapshot_url": f"/api/media/event_snapshots/{clean_snap}" if clean_snap else None,
            "video_url": f"/api/media/recordings/{vid}"
            if (vid and not vid.startswith("ev_"))
            else (f"/api/media/event_recordings/{vid}" if vid else None),
            "size_bytes": row["size_bytes"],
        }
