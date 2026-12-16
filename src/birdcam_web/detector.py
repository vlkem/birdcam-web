from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any

from birdcam_web.camera import camera_service
from birdcam_web.config import settings
from birdcam_web.db import EventDB
from birdcam_web.push import PushService
from birdcam_web.storage import delete_media, enforce_events_quota
from birdcam_web.vision import (
    BirdBox,
    YoloBirdDetector,
    classify_bird_crop,
    draw_detection_overlay,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ActiveVisitSession:
    event_id: int
    species_key: str
    best_confidence: float
    snapshot_file: str
    started_mono: float
    last_seen_mono: float
    clean_snapshot_file: str


class BirdDetectorWorker:
    def __init__(self, db: EventDB, push: PushService) -> None:
        self.db = db
        self.push = push
        self.yolo = YoloBirdDetector(settings.yolo_model_path)
        self._task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._session: ActiveVisitSession | None = None
        self._consecutive_hits: int = 0
        self._last_push_by_species: dict[str, float] = {}

    def start(self) -> None:
        if not settings.ai_enabled or self._task is not None:
            return
        self._task = asyncio.create_task(self._run_loop(), name="bird-detector-worker")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

        for task in list(self._bg_tasks):
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
            self._bg_tasks.clear()

    def _spawn_bg(self, coro: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def get_status(self) -> dict[str, Any]:
        return {
            "enabled": settings.ai_enabled,
            "model_loaded": self.yolo.is_ready,
            "active_visit": self._session.species_key if self._session else None,
        }

    async def _run_loop(self) -> None:
        await asyncio.sleep(2.0)
        while True:
            try:
                status = await camera_service.get_status()
                if not status["go2rtc_online"]:
                    self._check_session_expiry()
                    await asyncio.sleep(5.0)
                    continue

                frame_bytes = await camera_service.capture_frame_bytes()
                boxes = await asyncio.to_thread(
                    self.yolo.detect_birds,
                    frame_bytes,
                    settings.ai_confidence_threshold,
                )

                if boxes:
                    await self._handle_detection(frame_bytes, boxes)
                else:
                    self._consecutive_hits = 0
                    self._check_session_expiry()

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Detector loop skipped frame: %s", exc)

            await asyncio.sleep(settings.ai_poll_interval_sec)

    def _check_session_expiry(self) -> None:
        if self._session is None:
            return
        idle_sec = time.monotonic() - self._session.last_seen_mono
        if idle_sec >= settings.ai_session_timeout_sec:
            logger.info(
                "Closed bird visit session #%s (%s)",
                self._session.event_id,
                self._session.species_key,
            )
            self._session = None

    async def _handle_detection(self, clean_jpeg: bytes, boxes: list[BirdBox]) -> None:
        now_mono = time.monotonic()
        primary_box = max(boxes, key=lambda b: b.confidence * (b.area**0.25))

        # Case 1: Bird is continuing an already active visit session (e.g. sitting for 10 mins)
        if self._session is not None:
            self._session.last_seen_mono = now_mono
            if primary_box.confidence >= self._session.best_confidence + 0.06:
                await self._upgrade_session_snapshot(clean_jpeg, boxes, primary_box.confidence)
            return

        # Case 2: Require N consecutive detections (debounce) before opening a new visit
        self._consecutive_hits += 1
        if self._consecutive_hits < settings.ai_confirm_frames:
            return

        self._consecutive_hits = 0
        species_key, confidence = await asyncio.to_thread(
            classify_bird_crop,
            clean_jpeg,
            primary_box,
            settings.gemini_api_key,
        )
        annotated_jpeg = await asyncio.to_thread(
            draw_detection_overlay,
            clean_jpeg,
            boxes,
            species_key,
            confidence,
            settings.default_lang,
        )

        snap_name, snap_size = camera_service.save_event_snapshot(annotated_jpeg, prefix="ev_ai")
        clean_name, clean_size = camera_service.save_event_snapshot(clean_jpeg, prefix="ev_clean")
        event = self.db.add_event(
            source="auto",
            species_key=species_key,
            confidence=confidence,
            snapshot_file=snap_name,
            clean_snapshot_file=clean_name,
            size_bytes=snap_size + clean_size,
            album_dir=settings.album_dir,
            clean_frame_bytes=clean_jpeg,
        )
        self._session = ActiveVisitSession(
            event_id=int(event["id"]),
            species_key=species_key,
            best_confidence=primary_box.confidence,
            snapshot_file=snap_name,
            clean_snapshot_file=clean_name,
            started_mono=now_mono,
            last_seen_mono=now_mono,
        )

        for pruned in enforce_events_quota():
            self.db.unlink_media_file(pruned, manual_delete=False)

        # Anti-spam push cooldown per species
        last_push = self._last_push_by_species.get(species_key, 0.0)
        if (now_mono - last_push) >= settings.ai_notify_cooldown_sec:
            self._last_push_by_species[species_key] = now_mono
            self._spawn_bg(self.push.notify_bird_event(event, self.db))

        # Record 15-second auto video clip in background and attach to this visit
        if settings.ai_auto_clip_sec > 0:
            self._spawn_bg(self._record_and_attach_clip(int(event["id"]), settings.ai_auto_clip_sec))

    async def _upgrade_session_snapshot(
        self,
        clean_jpeg: bytes,
        boxes: list[BirdBox],
        new_box_conf: float,
    ) -> None:
        if self._session is None:
            return
        annotated_jpeg = await asyncio.to_thread(
            draw_detection_overlay,
            clean_jpeg,
            boxes,
            self._session.species_key,
            new_box_conf,
            settings.default_lang,
        )
        old_ai = self._session.snapshot_file
        old_clean = self._session.clean_snapshot_file
        new_ai, ai_size = camera_service.save_event_snapshot(annotated_jpeg, prefix="ev_ai")
        new_clean, clean_size = camera_service.save_event_snapshot(clean_jpeg, prefix="ev_clean")

        self.db.update_event_media(
            self._session.event_id,
            confidence=round(new_box_conf, 2),
            snapshot_file=new_ai,
            clean_snapshot_file=new_clean,
            added_bytes=ai_size + clean_size,
        )
        with contextlib.suppress(ValueError):
            delete_media("event_snapshots", old_ai)
            delete_media("event_snapshots", old_clean)

        cover_path = settings.album_dir / f"{self._session.species_key}.jpg"
        cover_path.write_bytes(clean_jpeg)

        self._session.best_confidence = new_box_conf
        self._session.snapshot_file = new_ai
        self._session.clean_snapshot_file = new_clean

    async def _record_and_attach_clip(self, event_id: int, duration_sec: int) -> None:
        clip = await camera_service.record_event_clip(duration_sec=duration_sec)
        if clip is None:
            return
        clip_name, clip_size = clip
        self.db.update_event_media(event_id, video_file=clip_name, added_bytes=clip_size)
        for pruned in enforce_events_quota():
            self.db.unlink_media_file(pruned, manual_delete=False)
