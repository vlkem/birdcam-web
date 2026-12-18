from __future__ import annotations

import shutil
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from birdcam_web.species import SPECIES_CATALOG, get_species_info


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

                CREATE TABLE IF NOT EXISTS gallery_event_links (
                    source_media TEXT PRIMARY KEY,
                    event_id INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_gallery_links_event
                    ON gallery_event_links(event_id);
                """
            )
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

    def link_gallery_media(self, source_media: str, event_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gallery_event_links (source_media, event_id)
                VALUES (?, ?)
                ON CONFLICT(source_media) DO UPDATE SET event_id = excluded.event_id
                """,
                (source_media, event_id),
            )

    def remove_gallery_link(self, source_media: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM gallery_event_links WHERE source_media = ?",
                (source_media,),
            )

    def get_event_for_gallery_media(self, source_media: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            link = conn.execute(
                "SELECT event_id FROM gallery_event_links WHERE source_media = ?",
                (source_media,),
            ).fetchone()
            if link is None:
                return None
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (link["event_id"],),
            ).fetchone()
            if row is None:
                conn.execute(
                    "DELETE FROM gallery_event_links WHERE source_media = ?",
                    (source_media,),
                )
                return None
            counts = self._species_event_counts(conn)
        return self._format_event_row(row, counts)

    def get_gallery_links_map(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            counts = self._species_event_counts(conn)
            rows = conn.execute(
                """
                SELECT l.source_media, e.*
                FROM gallery_event_links l
                JOIN events e ON e.id = l.event_id
                """
            ).fetchall()
        return {str(r["source_media"]): self._format_event_row(r, counts) for r in rows}

    def backfill_manual_links_by_mtime(self, media_by_ts: dict[int, str]) -> None:
        if not media_by_ts:
            return
        with self._connect() as conn:
            unlinked = conn.execute(
                """
                SELECT id, created_at
                FROM events
                WHERE source = 'manual'
                  AND id NOT IN (SELECT event_id FROM gallery_event_links)
                """
            ).fetchall()
            for row in unlinked:
                try:
                    dt = datetime.fromisoformat(str(row["created_at"]))
                    if dt.tzinfo is None:
                        dt = dt.astimezone()
                    ts = int(dt.timestamp())
                except ValueError:
                    continue
                for candidate_ts in (ts, ts - 1, ts + 1):
                    source_key = media_by_ts.get(candidate_ts)
                    if source_key:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO gallery_event_links (source_media, event_id)
                            VALUES (?, ?)
                            """,
                            (source_key, int(row["id"])),
                        )
                        break

    def find_overlapping_auto_event(
        self,
        start_dt: datetime,
        end_dt: datetime,
        *,
        window_sec: int = 75,
    ) -> dict[str, Any] | None:
        start_ts = start_dt.timestamp()
        end_ts = max(end_dt.timestamp(), start_ts)
        win_start = start_ts - window_sec
        win_end = end_ts + window_sec

        best_row: sqlite3.Row | None = None
        best_distance = float("inf")

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM events
                WHERE source = 'auto'
                ORDER BY created_at DESC, id DESC
                LIMIT 300
                """
            ).fetchall()
            for row in rows:
                try:
                    ev_dt = datetime.fromisoformat(str(row["created_at"]))
                    if ev_dt.tzinfo is None:
                        ev_dt = ev_dt.astimezone()
                    ev_ts = ev_dt.timestamp()
                except ValueError:
                    continue

                if win_start <= ev_ts <= win_end:
                    if start_ts <= ev_ts <= end_ts:
                        dist = 0.0
                    else:
                        dist = min(abs(ev_ts - start_ts), abs(ev_ts - end_ts))
                    if dist < best_distance:
                        best_distance = dist
                        best_row = row

            if best_row is None:
                return None
            counts = self._species_event_counts(conn)

        return self._format_event_row(best_row, counts)

    def known_media_filenames(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT snapshot_file, clean_snapshot_file, video_file FROM events").fetchall()
        names: set[str] = set()
        for r in rows:
            for key in ("snapshot_file", "clean_snapshot_file", "video_file"):
                if r[key]:
                    names.add(str(r[key]))
        return names

    def get_protected_media_filenames(self) -> set[str]:
        """Return all 3 media files for the single best reference visit of every species."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT species_key, snapshot_file, clean_snapshot_file, video_file
                FROM events
                WHERE species_key IS NOT NULL
                ORDER BY
                    (video_file IS NOT NULL) DESC,
                    (clean_snapshot_file IS NOT NULL) DESC,
                    (snapshot_file IS NOT NULL) DESC,
                    COALESCE(confidence, 0) DESC,
                    id ASC
                """
            ).fetchall()

        seen_species: set[str] = set()
        protected: set[str] = set()
        for row in rows:
            sp_key = str(row["species_key"])
            if sp_key in seen_species:
                continue
            seen_species.add(sp_key)
            for col in ("snapshot_file", "clean_snapshot_file", "video_file"):
                if row[col]:
                    protected.add(str(row[col]))
        return protected

    def is_media_protected_from_manual_delete(self, filename: str) -> bool:
        """Return True if deleting this file would touch the last remaining visit of a species."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT species_key
                FROM events
                WHERE (snapshot_file = ? OR clean_snapshot_file = ? OR video_file = ?)
                  AND species_key IS NOT NULL
                """,
                (filename, filename, filename),
            ).fetchall()
            for row in rows:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM events WHERE species_key = ?",
                    (row["species_key"],),
                ).fetchone()[0]
                if int(cnt) <= 1:
                    return True
        return False

    def _species_event_counts(self, conn: sqlite3.Connection) -> dict[str, int]:
        rows = conn.execute(
            """
            SELECT species_key, COUNT(*) AS cnt
            FROM events
            WHERE species_key IS NOT NULL
            GROUP BY species_key
            """
        ).fetchall()
        return {str(r["species_key"]): int(r["cnt"]) for r in rows}

    def _upsert_album_for_species(
        self,
        conn: sqlite3.Connection,
        species_key: str,
        *,
        iso_ts: str,
        conf_val: float,
        album_dir: Path | None = None,
        clean_frame_bytes: bytes | None = None,
        source_photo_path: Path | None = None,
        increment_visits: bool = True,
    ) -> None:
        existing = conn.execute(
            "SELECT visits_count, best_confidence, cover_file FROM bird_album WHERE species_key = ?",
            (species_key,),
        ).fetchone()

        cover_filename = f"{species_key}.jpg"
        should_update_cover = False

        if album_dir is not None and (clean_frame_bytes is not None or source_photo_path is not None):
            album_dir.mkdir(parents=True, exist_ok=True)
            cover_path = album_dir / cover_filename
            if existing is None or not cover_path.is_file() or conf_val >= float(existing["best_confidence"] or 0.0):
                if clean_frame_bytes is not None:
                    cover_path.write_bytes(clean_frame_bytes)
                    should_update_cover = True
                elif source_photo_path is not None and source_photo_path.is_file():
                    shutil.copy2(source_photo_path, cover_path)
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
            add_v = 1 if increment_visits else 0
            conn.execute(
                """
                UPDATE bird_album
                SET visits_count = visits_count + ?,
                    best_confidence = ?,
                    last_seen = MAX(last_seen, ?),
                    cover_file = ?
                WHERE species_key = ?
                """,
                (add_v, new_best, iso_ts, new_cover, species_key),
            )

    def _reconcile_album_after_removal(
        self,
        conn: sqlite3.Connection,
        species_key: str,
        *,
        events_snapshots_dir: Path | None = None,
        album_dir: Path | None = None,
    ) -> None:
        rem_rows = conn.execute(
            """
            SELECT created_at, confidence, clean_snapshot_file, snapshot_file
            FROM events
            WHERE species_key = ?
            ORDER BY COALESCE(confidence, 0) DESC, created_at DESC
            """,
            (species_key,),
        ).fetchall()

        cur = conn.execute(
            "SELECT visits_count, cover_file FROM bird_album WHERE species_key = ?",
            (species_key,),
        ).fetchone()
        if cur is None:
            return

        if not rem_rows:
            if album_dir is not None and cur["cover_file"]:
                (album_dir / str(cur["cover_file"])).unlink(missing_ok=True)
            conn.execute("DELETE FROM bird_album WHERE species_key = ?", (species_key,))
            return

        best_row = rem_rows[0]
        best_conf = float(best_row["confidence"] or 0.0)
        first_seen = min(str(r["created_at"]) for r in rem_rows)
        last_seen = max(str(r["created_at"]) for r in rem_rows)
        new_visits = max(len(rem_rows), int(cur["visits_count"]) - 1)

        cover_name = cur["cover_file"]
        if album_dir is not None and events_snapshots_dir is not None:
            candidate_name = best_row["clean_snapshot_file"] or best_row["snapshot_file"]
            if candidate_name:
                src = events_snapshots_dir / str(candidate_name)
                if src.is_file():
                    album_dir.mkdir(parents=True, exist_ok=True)
                    cover_name = f"{species_key}.jpg"
                    shutil.copy2(src, album_dir / cover_name)

        conn.execute(
            """
            UPDATE bird_album
            SET visits_count = ?,
                best_confidence = ?,
                first_seen = ?,
                last_seen = ?,
                cover_file = ?
            WHERE species_key = ?
            """,
            (new_visits, best_conf, first_seen, last_seen, cover_name, species_key),
        )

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
                self._upsert_album_for_species(
                    conn,
                    species_key,
                    iso_ts=iso_ts,
                    conf_val=conf_val,
                    album_dir=album_dir,
                    clean_frame_bytes=clean_frame_bytes,
                    increment_visits=True,
                )

            counts = self._species_event_counts(conn)
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()

        return self._format_event_row(row, counts)

    def update_event_media(
        self,
        event_id: int,
        *,
        species_key: str | None = None,
        confidence: float | None = None,
        snapshot_file: str | None = None,
        clean_snapshot_file: str | None = None,
        video_file: str | None = None,
        added_bytes: int = 0,
        events_snapshots_dir: Path | None = None,
        album_dir: Path | None = None,
        clean_frame_bytes: bytes | None = None,
    ) -> None:
        with self._connect() as conn:
            cur_row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
            if cur_row is None:
                return

            old_species = cur_row["species_key"]
            target_species = species_key or old_species

            if confidence is not None and snapshot_file is not None:
                sp_ru = cur_row["species_ru"]
                sp_en = cur_row["species_en"]
                if target_species:
                    info = get_species_info(str(target_species))
                    sp_ru = info["name_ru"]
                    sp_en = info["name_en"]

                conn.execute(
                    """
                    UPDATE events
                    SET species_key = ?,
                        species_ru = ?,
                        species_en = ?,
                        confidence = ?,
                        snapshot_file = ?,
                        clean_snapshot_file = COALESCE(?, clean_snapshot_file),
                        size_bytes = MAX(0, size_bytes + ?)
                    WHERE id = ?
                    """,
                    (
                        target_species,
                        sp_ru,
                        sp_en,
                        confidence,
                        snapshot_file,
                        clean_snapshot_file,
                        added_bytes,
                        event_id,
                    ),
                )

                if old_species and target_species and old_species != target_species:
                    self._reconcile_album_after_removal(
                        conn,
                        str(old_species),
                        events_snapshots_dir=events_snapshots_dir,
                        album_dir=album_dir,
                    )
                    self._upsert_album_for_species(
                        conn,
                        str(target_species),
                        iso_ts=str(cur_row["created_at"]),
                        conf_val=float(confidence),
                        album_dir=album_dir,
                        clean_frame_bytes=clean_frame_bytes,
                        increment_visits=True,
                    )
                elif target_species:
                    self._upsert_album_for_species(
                        conn,
                        str(target_species),
                        iso_ts=str(cur_row["created_at"]),
                        conf_val=float(confidence),
                        album_dir=album_dir,
                        clean_frame_bytes=clean_frame_bytes,
                        increment_visits=False,
                    )

            if video_file is not None:
                conn.execute(
                    """
                    UPDATE events
                    SET video_file = ?, size_bytes = MAX(0, size_bytes + ?)
                    WHERE id = ?
                    """,
                    (video_file, added_bytes, event_id),
                )

    def get_event_by_id(self, event_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
            if row is None:
                return None
            counts = self._species_event_counts(conn)
        return self._format_event_row(row, counts)

    def reassign_event_species(
        self,
        event_id: int,
        new_species_key: str,
        *,
        new_snapshot_file: str | None = None,
        size_delta: int = 0,
        events_snapshots_dir: Path | None = None,
        album_dir: Path | None = None,
    ) -> dict[str, Any] | None:
        info = get_species_info(new_species_key)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
            if row is None:
                return None

            old_species = row["species_key"]
            snap_to_save = new_snapshot_file or row["snapshot_file"]
            new_conf = float(row["confidence"] or 0.99)

            conn.execute(
                """
                UPDATE events
                SET species_key = ?,
                    species_ru = ?,
                    species_en = ?,
                    snapshot_file = ?,
                    size_bytes = MAX(0, size_bytes + ?)
                WHERE id = ?
                """,
                (
                    new_species_key,
                    info["name_ru"],
                    info["name_en"],
                    snap_to_save,
                    size_delta,
                    event_id,
                ),
            )

            if old_species and old_species != new_species_key:
                self._reconcile_album_after_removal(
                    conn,
                    str(old_species),
                    events_snapshots_dir=events_snapshots_dir,
                    album_dir=album_dir,
                )

            src_photo: Path | None = None
            if events_snapshots_dir is not None:
                photo_name = row["clean_snapshot_file"] or snap_to_save
                if photo_name:
                    src_photo = events_snapshots_dir / str(photo_name)

            self._upsert_album_for_species(
                conn,
                new_species_key,
                iso_ts=str(row["created_at"]),
                conf_val=new_conf,
                album_dir=album_dir,
                source_photo_path=src_photo,
                increment_visits=(old_species != new_species_key),
            )

            counts = self._species_event_counts(conn)
            updated = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()

        return self._format_event_row(updated, counts)

    def delete_event_by_id(
        self,
        event_id: int,
        *,
        force: bool = False,
        events_snapshots_dir: Path | None = None,
        album_dir: Path | None = None,
    ) -> list[tuple[str, str]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
            if row is None:
                return []

            sp_key = row["species_key"]
            if sp_key and not force:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM events WHERE species_key = ?",
                    (sp_key,),
                ).fetchone()[0]
                if int(cnt) <= 1:
                    raise PermissionError("Last remaining record of this species is protected")

            files_to_remove: list[tuple[str, str]] = []
            for snap_col in ("snapshot_file", "clean_snapshot_file"):
                if row[snap_col]:
                    files_to_remove.append(("event_snapshots", str(row[snap_col])))
            if row["video_file"]:
                vid = str(row["video_file"])
                mtype = "recordings" if not vid.startswith("ev_") else "event_recordings"
                files_to_remove.append((mtype, vid))

            conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            conn.execute("DELETE FROM gallery_event_links WHERE event_id = ?", (event_id,))

            if sp_key:
                self._reconcile_album_after_removal(
                    conn,
                    str(sp_key),
                    events_snapshots_dir=events_snapshots_dir,
                    album_dir=album_dir,
                )

        return files_to_remove

    def list_events(
        self,
        *,
        event_date: str | None = None,
        species_key: str | None = None,
        source: str | None = None,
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
            counts = self._species_event_counts(conn)
            rows = conn.execute(query, params).fetchall()

        return [self._format_event_row(r, counts) for r in rows]

    def list_event_dates(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT event_date
                FROM events
                ORDER BY event_date DESC
                LIMIT 60
                """
            ).fetchall()
        return [str(r["event_date"]) for r in rows]

    def get_today_summary(self) -> dict[str, Any]:
        today_str = datetime.now().astimezone().strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT created_at, species_key, species_ru, species_en
                FROM events
                WHERE event_date = ?
                """,
                (today_str,),
            ).fetchall()

        if not rows:
            return {
                "date": today_str,
                "visits_today": 0,
                "unique_species_today": 0,
                "peak_hour": None,
                "top_species_ru": None,
                "top_species_en": None,
                "top_species_count": 0,
            }

        hour_counter: Counter[str] = Counter()
        species_counter: Counter[str] = Counter()
        names_map: dict[str, tuple[str, str]] = {}

        for r in rows:
            ts = str(r["created_at"])
            if "T" in ts and len(ts.split("T", maxsplit=1)[1]) >= 2:
                hh = ts.split("T", maxsplit=1)[1][:2]
                if hh.isdigit():
                    next_hh = f"{(int(hh) + 1) % 24:02d}"
                    hour_counter[f"{hh}:00–{next_hh}:00"] += 1

            if r["species_key"]:
                sk = str(r["species_key"])
                species_counter[sk] += 1
                info = get_species_info(sk)
                names_map[sk] = (
                    str(r["species_ru"] or info["name_ru"]),
                    str(r["species_en"] or info["name_en"]),
                )

        peak_hour = hour_counter.most_common(1)[0][0] if hour_counter else None
        top_ru: str | None = None
        top_en: str | None = None
        top_cnt = 0
        if species_counter:
            top_sk, top_cnt = species_counter.most_common(1)[0]
            top_ru, top_en = names_map[top_sk]

        return {
            "date": today_str,
            "visits_today": len(rows),
            "unique_species_today": len(species_counter),
            "peak_hour": peak_hour,
            "top_species_ru": top_ru,
            "top_species_en": top_en,
            "top_species_count": top_cnt,
        }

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
                    "best_confidence": round(float(r["best_confidence"] or 0.0), 2),
                    "first_seen": r["first_seen"],
                    "last_seen": r["last_seen"],
                    "cover_url": f"/api/media/album/{cover}" if cover else None,
                }
            )
        return album

    def get_undiscovered_species(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            discovered = {
                str(r["species_key"])
                for r in conn.execute("SELECT species_key FROM bird_album WHERE visits_count > 0").fetchall()
            }

        undiscovered: list[dict[str, Any]] = []
        for key, info in SPECIES_CATALOG.items():
            if key in discovered:
                continue
            undiscovered.append(
                {
                    "species_key": key,
                    "name_ru": info["name_ru"],
                    "name_en": info["name_en"],
                    "diet_ru": info["diet_ru"],
                    "diet_en": info["diet_en"],
                    "fact_ru": info["fact_ru"],
                    "fact_en": info["fact_en"],
                }
            )
        return undiscovered

    def unlink_media_file(
        self,
        filename: str,
        *,
        manual_delete: bool = True,
        events_snapshots_dir: Path | None = None,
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

            conn.execute("UPDATE events SET snapshot_file = NULL WHERE snapshot_file = ?", (filename,))
            conn.execute("UPDATE events SET clean_snapshot_file = NULL WHERE clean_snapshot_file = ?", (filename,))
            conn.execute("UPDATE events SET video_file = NULL WHERE video_file = ?", (filename,))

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
                    conn.execute("DELETE FROM gallery_event_links WHERE event_id = ?", (row["id"],))
                    if manual_delete and row["species_key"]:
                        self._reconcile_album_after_removal(
                            conn,
                            str(row["species_key"]),
                            events_snapshots_dir=events_snapshots_dir,
                            album_dir=album_dir,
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
            conn.execute("DELETE FROM gallery_event_links WHERE event_id NOT IN (SELECT id FROM events)")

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
    def _format_event_row(
        row: sqlite3.Row,
        species_counts: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        snap = row["snapshot_file"]
        clean_snap = row["clean_snapshot_file"]
        vid = row["video_file"]
        sp_key = row["species_key"]
        sp_count = (species_counts or {}).get(str(sp_key), 1) if sp_key else 0
        is_protected = bool(sp_key and sp_count <= 1)

        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "event_date": row["event_date"],
            "source": row["source"],
            "species_key": sp_key,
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
            "species_event_count": sp_count,
            "is_protected": is_protected,
        }
