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


def _box_quality(box: BirdBox) -> float:
    return box.confidence * (max(box.area, 1) ** 0.15)


@dataclass(slots=True)
class ActiveVisitSession:
    event_id: int
    species_key: str
    best_species_conf: float
    best_box_quality: float
    snapshot_file: str
    clean_snapshot_file: str
    snapshot_bytes: int
    started_mono: float
    last_seen_mono: float
    last_upgrade_check_mono: float
    upgrades_count: int = 0
    clip_recording: bool = False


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
        self._awake_idle_since: float | None = None
        self._sleep_cooldown_until: float = 0.0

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

        if self._session is not None and self._session.clip_recording:
            await self._finalize_session_clip()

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
            "clip_recording": bool(self._session and self._session.clip_recording),
        }

    def notify_species_reassigned(self, event_id: int, new_species_key: str) -> None:
        if self._session is not None and self._session.event_id == event_id:
            self._session.species_key = new_species_key
            self._session.best_species_conf = 1.0

    async def notify_event_deleted(self, event_id: int) -> None:
        if self._session is not None and self._session.event_id == event_id:
            if self._session.clip_recording:
                self._session.clip_recording = False
                clip = await camera_service.stop_event_clip()
                if clip is not None:
                    with contextlib.suppress(ValueError):
                        delete_media("event_recordings", clip[0])
            self._session = None

    def _enforce_protected_quota(self) -> None:
        protected = self.db.get_protected_media_filenames()
        for pruned in enforce_events_quota(protected):
            self.db.unlink_media_file(
                pruned,
                manual_delete=False,
                events_snapshots_dir=settings.events_snapshots_dir,
                album_dir=settings.album_dir,
            )

    async def _run_loop(self) -> None:
        await asyncio.sleep(2.0)
        while True:
            try:
                status = await camera_service.get_status()
                if not status["go2rtc_online"] or not status["camera_online"]:
                    self._consecutive_hits = 0
                    self._awake_idle_since = None
                    self._sleep_cooldown_until = 0.0
                    await self._check_session_timers()
                    await asyncio.sleep(2.0)
                    continue

                now_mono = time.monotonic()
                if now_mono < self._sleep_cooldown_until and self._session is None:
                    await self._check_session_timers()
                    await asyncio.sleep(5.0)
                    continue

                frame_bytes = await camera_service.capture_frame_bytes()
                boxes = await asyncio.to_thread(
                    self.yolo.detect_birds,
                    frame_bytes,
                    settings.ai_confidence_threshold,
                )

                if boxes:
                    self._awake_idle_since = None
                    await self._handle_detection(frame_bytes, boxes)
                else:
                    self._consecutive_hits = 0
                    await self._check_session_timers()
                    if self._session is None and settings.camera_mode == "rtsp":
                        if self._awake_idle_since is None:
                            self._awake_idle_since = time.monotonic()
                        elif (time.monotonic() - self._awake_idle_since) >= 25.0:
                            self._sleep_cooldown_until = time.monotonic() + 60.0
                            self._awake_idle_since = None
                            logger.info("No birds for 25s; pausing polling for 60s so battery camera can sleep")

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._consecutive_hits = 0
                await self._check_session_timers()
                logger.debug("Detector loop skipped frame: %s", exc)

            await asyncio.sleep(settings.ai_poll_interval_sec)

    async def _finalize_session_clip(self) -> None:
        if self._session is None or not self._session.clip_recording:
            return
        event_id = self._session.event_id
        self._session.clip_recording = False

        clip = await camera_service.stop_event_clip()
        if clip is None:
            return

        clip_name, clip_size = clip
        self.db.update_event_media(event_id, video_file=clip_name, added_bytes=clip_size)
        self._enforce_protected_quota()
        logger.info("Attached dynamic clip %s (%d bytes) to visit #%s", clip_name, clip_size, event_id)

    async def _check_session_timers(self) -> None:
        if self._session is None:
            return

        idle_sec = time.monotonic() - self._session.last_seen_mono

        # Stop recording video shortly after the bird flies away (or if max_clip_sec finished naturally)
        if self._session.clip_recording and (
            idle_sec >= settings.ai_clip_tail_sec or not camera_service.is_event_clip_recording
        ):
            await self._finalize_session_clip()

        # Close anti-spam visit session after longer timeout
        if self._session is not None and idle_sec >= settings.ai_session_timeout_sec:
            if self._session.clip_recording:
                await self._finalize_session_clip()
            logger.info(
                "Closed bird visit session #%s (%s)",
                self._session.event_id,
                self._session.species_key,
            )
            self._session = None

    async def _handle_detection(self, clean_jpeg: bytes, boxes: list[BirdBox]) -> None:
        now_mono = time.monotonic()
        primary_box = max(boxes, key=_box_quality)
        quality = _box_quality(primary_box)

        # Case 1: Bird is still at the feeder in an active visit session
        if self._session is not None:
            self._session.last_seen_mono = now_mono

            if self._session.clip_recording and not camera_service.is_event_clip_recording:
                await self._finalize_session_clip()

            if self._session is None:
                return

            can_retry = self._session.upgrades_count < 5 and (now_mono - self._session.last_upgrade_check_mono) >= 2.5
            sharper_pose = quality >= self._session.best_box_quality * 1.08
            uncertain_species = (
                self._session.best_species_conf < 0.78 and primary_box.confidence >= settings.ai_confidence_threshold
            )

            if can_retry and (sharper_pose or uncertain_species):
                self._session.last_upgrade_check_mono = now_mono
                self._session.upgrades_count += 1
                await self._maybe_upgrade_session(clean_jpeg, boxes, primary_box, quality)
            return

        # Case 2: Debounce N consecutive frames before opening a new visit
        self._consecutive_hits += 1
        if self._consecutive_hits < settings.ai_confirm_frames:
            return

        self._consecutive_hits = 0

        # Start recording video immediately upon confirming the bird
        clip_started = False
        if settings.ai_max_clip_sec > 0:
            clip_path = await camera_service.start_event_clip(max_duration_sec=settings.ai_max_clip_sec)
            clip_started = clip_path is not None

        try:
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
            total_snap_bytes = snap_size + clean_size

            event = self.db.add_event(
                source="auto",
                species_key=species_key,
                confidence=confidence,
                snapshot_file=snap_name,
                clean_snapshot_file=clean_name,
                size_bytes=total_snap_bytes,
                album_dir=settings.album_dir,
                clean_frame_bytes=clean_jpeg,
            )
        except Exception:
            if clip_started:
                aborted = await camera_service.stop_event_clip()
                if aborted is not None:
                    with contextlib.suppress(ValueError):
                        delete_media("event_recordings", aborted[0])
            raise

        self._session = ActiveVisitSession(
            event_id=int(event["id"]),
            species_key=species_key,
            best_species_conf=confidence,
            best_box_quality=quality,
            snapshot_file=snap_name,
            clean_snapshot_file=clean_name,
            snapshot_bytes=total_snap_bytes,
            started_mono=now_mono,
            last_seen_mono=now_mono,
            last_upgrade_check_mono=now_mono,
            clip_recording=clip_started,
        )

        # Send push notification immediately (respecting per-species anti-spam cooldown)
        last_push = self._last_push_by_species.get(species_key)
        if last_push is None or (now_mono - last_push) >= settings.ai_notify_cooldown_sec:
            self._last_push_by_species[species_key] = now_mono
            self._spawn_bg(self.push.notify_bird_event(event, self.db))

        self._enforce_protected_quota()

    async def _maybe_upgrade_session(
        self,
        clean_jpeg: bytes,
        boxes: list[BirdBox],
        primary_box: BirdBox,
        box_quality: float,
    ) -> None:
        if self._session is None:
            return

        new_species, new_conf = await asyncio.to_thread(
            classify_bird_crop,
            clean_jpeg,
            primary_box,
            settings.gemini_api_key,
        )
        if self._session is None:
            return

        improved_conf = new_conf >= self._session.best_species_conf + 0.03
        same_species_sharper = (
            new_species == self._session.species_key
            and new_conf >= self._session.best_species_conf - 0.01
            and box_quality >= self._session.best_box_quality * 1.12
        )
        if not (improved_conf or same_species_sharper):
            return

        annotated_jpeg = await asyncio.to_thread(
            draw_detection_overlay,
            clean_jpeg,
            boxes,
            new_species,
            new_conf,
            settings.default_lang,
        )
        if self._session is None:
            return

        old_ai = self._session.snapshot_file
        old_clean = self._session.clean_snapshot_file
        old_bytes = self._session.snapshot_bytes

        new_ai, ai_size = camera_service.save_event_snapshot(annotated_jpeg, prefix="ev_ai")
        new_clean, clean_size = camera_service.save_event_snapshot(clean_jpeg, prefix="ev_clean")
        new_total_bytes = ai_size + clean_size

        self.db.update_event_media(
            self._session.event_id,
            species_key=new_species,
            confidence=round(new_conf, 2),
            snapshot_file=new_ai,
            clean_snapshot_file=new_clean,
            added_bytes=new_total_bytes - old_bytes,
            events_snapshots_dir=settings.events_snapshots_dir,
            album_dir=settings.album_dir,
            clean_frame_bytes=clean_jpeg,
        )
        with contextlib.suppress(ValueError):
            delete_media("event_snapshots", old_ai)
            delete_media("event_snapshots", old_clean)

        self._session.species_key = new_species
        self._session.best_species_conf = new_conf
        self._session.best_box_quality = max(self._session.best_box_quality, box_quality)
        self._session.snapshot_file = new_ai
        self._session.clean_snapshot_file = new_clean
        self._session.snapshot_bytes = new_total_bytes

    async def record_fixed_clip_for_event(self, event_id: int, duration_sec: int) -> None:
        clip = await camera_service.record_event_clip(duration_sec=duration_sec)
        if clip is None:
            return
        clip_name, clip_size = clip
        self.db.update_event_media(event_id, video_file=clip_name, added_bytes=clip_size)
        self._enforce_protected_quota()
