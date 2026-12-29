import asyncio
import base64
import contextlib
import random
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
import websockets
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from birdcam_web.auth import (
    _build_token,
    clear_session_cookie,
    is_authenticated,
    set_session_cookie,
    verify_password,
)
from birdcam_web.camera import camera_service
from birdcam_web.config import settings
from birdcam_web.db import EventDB
from birdcam_web.detector import BirdDetectorWorker
from birdcam_web.i18n import get_lang, get_translations
from birdcam_web.push import (
    PushService,
    get_monochrome_badge_png,
    verify_push_preview_sig,
)
from birdcam_web.species import SPECIES_CATALOG, get_species_info
from birdcam_web.storage import (
    MediaType,
    delete_media,
    enforce_events_quota,
    ensure_storage_dirs,
    get_storage_stats,
    list_media,
    migrate_legacy_storage,
    promote_event_to_gallery,
    resolve_media_path,
)
from birdcam_web.vision import BirdBox, classify_bird_crop, draw_detection_overlay

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
event_db = EventDB(settings.data_dir / "birdcam.db")
push_service = PushService(settings.data_dir)
detector_worker = BirdDetectorWorker(db=event_db, push=push_service)


class MediaRef(BaseModel):
    media_type: MediaType
    filename: str


class RecognizeMediaRequest(MediaRef):
    verify_only: bool = False


class BatchMediaRequest(BaseModel):
    items: list[MediaRef]


class ReassignSpeciesRequest(BaseModel):
    species_key: str


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscribeRequest(BaseModel):
    endpoint: str
    keys: PushKeys


class PushUnsubscribeRequest(BaseModel):
    endpoint: str


def require_auth(request: Request) -> None:
    if not is_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )


def _backfill_manual_gallery_links() -> None:
    media_by_ts: dict[int, str] = {}
    for mtype in ("snapshots", "recordings"):
        for item in list_media(mtype):  # type: ignore[arg-type]
            with contextlib.suppress(ValueError, OSError):
                p = resolve_media_path(mtype, item.filename)
                media_by_ts[int(p.stat().st_mtime)] = f"{mtype}/{item.filename}"
    if media_by_ts:
        event_db.backfill_manual_links_by_mtime(media_by_ts)


def _files_have_same_content(path_a: Path, path_b: Path, chunk_size: int = 65536) -> bool:
    try:
        st_a = path_a.stat()
        st_b = path_b.stat()
        if st_a.st_size != st_b.st_size:
            return False
        size = st_a.st_size
        if size == 0:
            return True
        with path_a.open("rb") as fa, path_b.open("rb") as fb:
            if fa.read(chunk_size) != fb.read(chunk_size):
                return False
            if size > chunk_size * 2:
                mid = size // 2
                fa.seek(mid)
                fb.seek(mid)
                if fa.read(chunk_size) != fb.read(chunk_size):
                    return False
            if size > chunk_size:
                end_pos = max(0, size - chunk_size)
                fa.seek(end_pos)
                fb.seek(end_pos)
                if fa.read(chunk_size) != fb.read(chunk_size):
                    return False
        return True
    except OSError:
        return False


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    ensure_storage_dirs()
    event_db.init_db()
    migrate_legacy_storage(event_db.known_media_filenames())
    event_db.sync_with_disk(
        settings.events_snapshots_dir,
        settings.events_recordings_dir,
        settings.album_dir,
    )
    _backfill_manual_gallery_links()
    push_service.ensure_keys()
    detector_worker.start()
    yield
    await detector_worker.stop()
    await camera_service.shutdown()


app = FastAPI(title="Birdcam Web", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.get("/sw.js", include_in_schema=False)
async def service_worker() -> FileResponse:
    return FileResponse(
        BASE_DIR / "static" / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> RedirectResponse:
    return RedirectResponse(url="/static/icon.png")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "mode": settings.camera_mode}


@app.get("/login")
async def login_page(request: Request) -> Response:
    if is_authenticated(request):
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    lang = get_lang(request)
    t = get_translations(lang)
    return templates.TemplateResponse(request, "login.html", {"error": None, "lang": lang, "t": t})


@app.post("/login")
async def login_submit(
    request: Request,
    password: Annotated[str, Form()],
) -> Response:
    lang = get_lang(request)
    t = get_translations(lang)
    if not verify_password(password):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": t["invalid_password"], "lang": lang, "t": t},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    set_session_cookie(response)
    return response


@app.post("/logout")
async def logout() -> RedirectResponse:
    response = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    clear_session_cookie(response)
    return response


@app.get("/")
async def index(request: Request) -> Response:
    if not is_authenticated(request):
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    lang = get_lang(request)
    t = get_translations(lang)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "camera_mode": settings.camera_mode,
            "max_storage_gb": settings.max_storage_gb,
            "lang": lang,
            "t": t,
        },
    )


@app.get("/api/status", dependencies=[Depends(require_auth)])
async def api_status() -> dict[str, Any]:
    recent = event_db.list_events(limit=5)
    return {
        "camera": await camera_service.get_status(),
        "storage": get_storage_stats(),
        "ai": detector_worker.get_status(),
        "latest_event": recent[0] if recent else None,
        "recent_events": recent,
        "today_summary": event_db.get_today_summary(),
    }


@app.get("/api/events", dependencies=[Depends(require_auth)])
async def api_events(
    date: str | None = None,
    species: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    safe_limit = min(max(limit, 1), 300)
    return {
        "events": event_db.list_events(event_date=date, species_key=species, limit=safe_limit),
        "dates": event_db.list_event_dates(),
        "today_summary": event_db.get_today_summary(),
        "catalog": [
            {
                "species_key": key,
                "name_ru": info["name_ru"],
                "name_en": info["name_en"],
            }
            for key, info in SPECIES_CATALOG.items()
        ],
    }


@app.get("/api/album", dependencies=[Depends(require_auth)])
async def api_album() -> dict[str, Any]:
    return {
        "species": event_db.get_bird_album(),
        "undiscovered": event_db.get_undiscovered_species(),
        "total_catalog": len(SPECIES_CATALOG),
    }


@app.post("/api/events/{event_id}/species", dependencies=[Depends(require_auth)])
async def api_reassign_event_species(
    event_id: int,
    payload: ReassignSpeciesRequest,
    request: Request,
) -> dict[str, Any]:
    if payload.species_key not in SPECIES_CATALOG:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unknown species key",
        )

    existing = event_db.get_event_by_id(event_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    new_snap_file: str | None = None
    size_delta = 0
    clean_name = existing.get("clean_snapshot_file")
    old_snap_name = existing.get("snapshot_file")

    if clean_name:
        clean_path = settings.events_snapshots_dir / str(clean_name)
        if clean_path.is_file():
            clean_bytes = clean_path.read_bytes()
            conf_val = float(existing.get("confidence") or 0.99)
            boxes: list[BirdBox] = []
            if detector_worker.yolo.is_ready:
                boxes = await asyncio.to_thread(detector_worker.yolo.detect_birds, clean_bytes, 0.25)
            if not boxes and settings.camera_mode == "demo":
                boxes = [BirdBox(x1=225, y1=96, x2=405, y2=262, confidence=conf_val)]

            annotated_jpeg = await asyncio.to_thread(
                draw_detection_overlay,
                clean_bytes,
                boxes,
                payload.species_key,
                conf_val,
                get_lang(request),
            )
            new_snap_file, new_size = camera_service.save_event_snapshot(annotated_jpeg, prefix="ev_ai")
            old_size = 0
            if old_snap_name:
                old_path = settings.events_snapshots_dir / str(old_snap_name)
                if old_path.is_file():
                    old_size = old_path.stat().st_size
            size_delta = new_size - old_size

    updated = event_db.reassign_event_species(
        event_id,
        payload.species_key,
        new_snapshot_file=new_snap_file,
        size_delta=size_delta,
        events_snapshots_dir=settings.events_snapshots_dir,
        album_dir=settings.album_dir,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    if new_snap_file and old_snap_name and old_snap_name != new_snap_file:
        with contextlib.suppress(ValueError):
            delete_media("event_snapshots", str(old_snap_name))

    detector_worker.notify_species_reassigned(event_id, payload.species_key)
    return updated


@app.delete("/api/events/{event_id}", dependencies=[Depends(require_auth)])
async def api_delete_event(event_id: int, force: bool = False) -> dict[str, Any]:
    existing = event_db.get_event_by_id(event_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    try:
        removed_files = event_db.delete_event_by_id(
            event_id,
            force=force,
            events_snapshots_dir=settings.events_snapshots_dir,
            album_dir=settings.album_dir,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    await detector_worker.notify_event_deleted(event_id)

    for media_type, filename in removed_files:
        with contextlib.suppress(ValueError):
            delete_media(media_type, filename)  # type: ignore[arg-type]

    return {"status": "deleted", "event_id": event_id}


@app.get("/api/push/badge.png", include_in_schema=False)
async def api_push_badge() -> Response:
    return Response(
        content=get_monochrome_badge_png(),
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/push/preview/{event_id}", include_in_schema=False)
async def api_push_preview(event_id: int, exp: int, sig: str) -> FileResponse:
    if not verify_push_preview_sig(event_id, exp, sig, settings.app_password):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired signature",
        )

    ev = event_db.get_event_by_id(event_id)
    if ev is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    for key in ("snapshot_file", "clean_snapshot_file"):
        fname = ev.get(key)
        if not fname:
            continue
        with contextlib.suppress(ValueError):
            path = resolve_media_path("event_snapshots", str(fname))
            if path.is_file():
                return FileResponse(
                    path,
                    media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=60"},
                )

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not found")


@app.get("/api/push/vapid-public-key", dependencies=[Depends(require_auth)])
async def api_vapid_public_key() -> dict[str, str]:
    return {"public_key": push_service.ensure_keys()}


@app.post("/api/push/subscribe", dependencies=[Depends(require_auth)])
async def api_push_subscribe(
    payload: PushSubscribeRequest,
    request: Request,
) -> dict[str, str]:
    event_db.upsert_push_subscription(
        endpoint=payload.endpoint,
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
        lang=get_lang(request),
    )
    return {"status": "subscribed"}


@app.post("/api/push/unsubscribe", dependencies=[Depends(require_auth)])
async def api_push_unsubscribe(payload: PushUnsubscribeRequest) -> dict[str, str]:
    event_db.remove_push_subscription(payload.endpoint)
    return {"status": "unsubscribed"}


@app.post("/api/events/simulate", dependencies=[Depends(require_auth)])
async def api_simulate_event(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    if settings.camera_mode != "demo":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Simulation is available only in demo mode",
        )

    try:
        raw_jpeg = await camera_service.capture_frame_bytes()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    lang = get_lang(request)
    species_key = random.choice(list(SPECIES_CATALOG.keys()))
    confidence = round(random.uniform(0.89, 0.99), 2)
    demo_box = BirdBox(x1=225, y1=96, x2=405, y2=262, confidence=confidence)

    annotated_jpeg = await asyncio.to_thread(
        draw_detection_overlay,
        raw_jpeg,
        [demo_box],
        species_key,
        confidence,
        lang,
    )
    snap_name, snap_size = camera_service.save_event_snapshot(annotated_jpeg, prefix="ev_ai")
    clean_name, clean_size = camera_service.save_event_snapshot(raw_jpeg, prefix="ev_clean")

    status_info = await camera_service.get_status()
    clip_name: str | None = None
    clip_size = 0
    if not status_info["go2rtc_online"]:
        clip = await camera_service.record_event_clip(duration_sec=4, demo_frame_bytes=raw_jpeg)
        if clip is not None:
            clip_name, clip_size = clip

    event = event_db.add_event(
        source="auto",
        species_key=species_key,
        confidence=confidence,
        snapshot_file=snap_name,
        clean_snapshot_file=clean_name,
        video_file=clip_name,
        size_bytes=snap_size + clean_size + clip_size,
        album_dir=settings.album_dir,
        clean_frame_bytes=raw_jpeg,
    )

    protected = event_db.get_protected_media_filenames()
    for pruned_file in enforce_events_quota(protected):
        event_db.unlink_media_file(
            pruned_file,
            manual_delete=False,
            events_snapshots_dir=settings.events_snapshots_dir,
            album_dir=settings.album_dir,
        )

    background_tasks.add_task(push_service.notify_bird_event, event, event_db)
    if status_info["go2rtc_online"]:
        background_tasks.add_task(detector_worker.record_fixed_clip_for_event, int(event["id"]), 6)
    return event


@app.get("/api/media", dependencies=[Depends(require_auth)])
async def api_media() -> dict[str, list[dict[str, Any]]]:
    links_map = event_db.get_gallery_links_map()
    result: dict[str, list[dict[str, Any]]] = {"snapshots": [], "recordings": []}
    for mtype in ("snapshots", "recordings"):
        for item in list_media(mtype):  # type: ignore[arg-type]
            d = asdict(item)
            d["recognized_event"] = links_map.get(f"{mtype}/{item.filename}")
            result[mtype].append(d)
    return result


@app.post("/api/snapshot", dependencies=[Depends(require_auth)])
async def api_snapshot() -> dict[str, Any]:
    try:
        item = await camera_service.take_snapshot()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return asdict(item)


@app.post("/api/record/start", dependencies=[Depends(require_auth)])
async def api_record_start() -> dict[str, Any]:
    try:
        return await camera_service.start_recording()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.post("/api/record/stop", dependencies=[Depends(require_auth)])
async def api_record_stop() -> dict[str, Any]:
    try:
        item = await camera_service.stop_recording()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return asdict(item)


@app.post("/api/media/promote", dependencies=[Depends(require_auth)])
async def api_promote_to_gallery(payload: MediaRef) -> dict[str, Any]:
    if payload.media_type not in ("event_snapshots", "event_recordings"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only event media can be saved to gallery",
        )
    try:
        src_path = resolve_media_path(payload.media_type, payload.filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not src_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    target_type: Literal["snapshots", "recordings"] = (
        "snapshots" if payload.media_type == "event_snapshots" else "recordings"
    )
    for existing_item in list_media(target_type):
        with contextlib.suppress(ValueError, OSError):
            cand_path = resolve_media_path(target_type, existing_item.filename)
            if _files_have_same_content(src_path, cand_path):
                res = asdict(existing_item)
                res["already_exists"] = True
                return res

    try:
        item = promote_event_to_gallery(payload.media_type, payload.filename)  # type: ignore[arg-type]
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    res = asdict(item)
    res["already_exists"] = False
    return res


def _get_video_duration_sec(video_path: Path, fallback_sec: float = 10.0) -> float:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return fallback_sec
    try:
        res = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        val = float((res.stdout or "").strip())
        if val > 0:
            return min(val, 600.0)
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return fallback_sec


def _extract_video_frames(video_path: Path, max_frames: int = 12) -> list[bytes]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is not installed")
    dur = _get_video_duration_sec(video_path, fallback_sec=float(max_frames))
    if dur > max_frames:
        fps_val = max(max_frames / dur, 0.2)
        vf_expr = f"fps={fps_val:.4f}"
    else:
        vf_expr = "fps=1"

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(video_path),
                "-vf",
                vf_expr,
                "-frames:v",
                str(max_frames),
                "-q:v",
                "3",
                str(tmp_path / "frame_%03d.jpg"),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
        files = sorted(tmp_path.glob("frame_*.jpg"))
        if not files:
            fallback = tmp_path / "frame_001.jpg"
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(fallback),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
            if fallback.is_file():
                files = [fallback]
        return [p.read_bytes() for p in files if p.stat().st_size > 0]


def _detect_best_bird_frame(
    frames: list[bytes],
    threshold: float,
) -> tuple[bytes, list[BirdBox], BirdBox] | None:
    best_frame: bytes | None = None
    best_boxes: list[BirdBox] = []
    best_primary: BirdBox | None = None
    best_quality = -1.0

    for frame in frames:
        boxes = detector_worker.yolo.detect_birds(frame, threshold)
        if not boxes:
            continue
        primary = max(boxes, key=lambda b: b.confidence * (max(b.area, 1) ** 0.15))
        quality = primary.confidence * (max(primary.area, 1) ** 0.15)
        if quality > best_quality:
            best_quality = quality
            best_frame = frame
            best_boxes = boxes
            best_primary = primary

    if best_frame is None or best_primary is None:
        return None
    return best_frame, best_boxes, best_primary


@app.post("/api/media/recognize", dependencies=[Depends(require_auth)])
async def api_recognize_gallery_media(
    request: Request,
    payload: RecognizeMediaRequest,
) -> dict[str, Any]:
    if payload.media_type not in ("snapshots", "recordings"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only gallery snapshots and recordings can be recognized",
        )
    if payload.filename.startswith("fav_"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Saved event media is already part of your events collection",
        )
    if not detector_worker.yolo.is_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI detection model is not loaded",
        )

    try:
        media_path = resolve_media_path(payload.media_type, payload.filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not media_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found")

    source_key = f"{payload.media_type}/{payload.filename}"
    existing_linked = event_db.get_event_for_gallery_media(source_key)
    if existing_linked is not None and not payload.verify_only:
        return {
            "detected": True,
            "verify_only": False,
            "already_recognized": True,
            "camera_already_captured": False,
            "event": existing_linked,
        }

    if payload.media_type == "snapshots":
        frames = [await asyncio.to_thread(media_path.read_bytes)]
    else:
        try:
            frames = await asyncio.to_thread(_extract_video_frames, media_path, 12)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

    if not frames:
        return {
            "detected": False,
            "verify_only": payload.verify_only,
            "already_recognized": False,
            "camera_already_captured": False,
            "event": existing_linked if payload.verify_only else None,
        }

    threshold = min(settings.ai_confidence_threshold, 0.20)
    found = await asyncio.to_thread(_detect_best_bird_frame, frames, threshold)
    if found is None:
        return {
            "detected": False,
            "verify_only": payload.verify_only,
            "already_recognized": False,
            "camera_already_captured": False,
            "event": existing_linked if payload.verify_only else None,
        }

    best_jpeg, boxes, primary_box = found
    lang = get_lang(request)

    if payload.verify_only:
        species_key, confidence = await asyncio.to_thread(
            classify_bird_crop,
            best_jpeg,
            primary_box,
            settings.gemini_api_key,
        )
        annotated_jpeg = await asyncio.to_thread(
            draw_detection_overlay,
            best_jpeg,
            boxes,
            species_key,
            confidence,
            lang,
        )
        sp_info = get_species_info(species_key)
        b64_img = base64.b64encode(annotated_jpeg).decode("ascii")
        return {
            "detected": True,
            "verify_only": True,
            "already_recognized": False,
            "camera_already_captured": False,
            "event": existing_linked,
            "verification": {
                "species_key": species_key,
                "species_ru": sp_info["name_ru"],
                "species_en": sp_info["name_en"],
                "confidence": round(confidence, 2),
                "preview_data_url": f"data:image/jpeg;base64,{b64_img}",
            },
        }

    end_dt = datetime.fromtimestamp(media_path.stat().st_mtime).astimezone()
    if payload.media_type == "recordings":
        dur_sec = await asyncio.to_thread(
            _get_video_duration_sec,
            media_path,
            float(max(len(frames), 1)),
        )
        start_dt = end_dt - timedelta(seconds=dur_sec)
    else:
        start_dt = end_dt

    overlapping_auto = event_db.find_overlapping_auto_event(start_dt, end_dt, window_sec=75)
    if overlapping_auto is not None:
        event_db.link_gallery_media(source_key, int(overlapping_auto["id"]))
        return {
            "detected": True,
            "verify_only": False,
            "already_recognized": False,
            "camera_already_captured": True,
            "event": overlapping_auto,
        }

    species_key, confidence = await asyncio.to_thread(
        classify_bird_crop,
        best_jpeg,
        primary_box,
        settings.gemini_api_key,
    )
    annotated_jpeg = await asyncio.to_thread(
        draw_detection_overlay,
        best_jpeg,
        boxes,
        species_key,
        confidence,
        lang,
    )

    snap_name, snap_size = camera_service.save_event_snapshot(annotated_jpeg, prefix="ev_ai")
    clean_name, clean_size = camera_service.save_event_snapshot(best_jpeg, prefix="ev_clean")

    clip_name: str | None = None
    clip_size = 0
    if payload.media_type == "recordings":
        settings.events_recordings_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S_%f")[:19]
        clip_name = f"ev_clip_{ts}.mp4"
        clip_dst = settings.events_recordings_dir / clip_name
        await asyncio.to_thread(shutil.copy2, media_path, clip_dst)
        clip_size = clip_dst.stat().st_size

    event = event_db.add_event(
        source="manual",
        species_key=species_key,
        confidence=round(confidence, 2),
        snapshot_file=snap_name,
        clean_snapshot_file=clean_name,
        video_file=clip_name,
        size_bytes=snap_size + clean_size + clip_size,
        album_dir=settings.album_dir,
        clean_frame_bytes=best_jpeg,
        created_at=end_dt,
    )
    event_db.link_gallery_media(source_key, int(event["id"]))

    protected = event_db.get_protected_media_filenames()
    for pruned_file in enforce_events_quota(protected):
        event_db.unlink_media_file(
            pruned_file,
            manual_delete=False,
            events_snapshots_dir=settings.events_snapshots_dir,
            album_dir=settings.album_dir,
        )

    return {
        "detected": True,
        "verify_only": False,
        "already_recognized": False,
        "camera_already_captured": False,
        "event": event,
    }


@app.post("/api/media/batch-delete", dependencies=[Depends(require_auth)])
async def api_batch_delete(payload: BatchMediaRequest) -> dict[str, int]:
    deleted_count = 0
    skipped_protected = 0
    seen: set[tuple[str, str]] = set()
    for item in payload.items:
        key = (item.media_type, item.filename)
        if key in seen:
            continue
        seen.add(key)

        if item.media_type in ("event_snapshots", "event_recordings") and (
            event_db.is_media_protected_from_manual_delete(item.filename)
        ):
            skipped_protected += 1
            continue

        try:
            if delete_media(item.media_type, item.filename):
                deleted_count += 1
            if item.media_type in ("snapshots", "recordings"):
                event_db.remove_gallery_link(f"{item.media_type}/{item.filename}")
            else:
                event_db.unlink_media_file(
                    item.filename,
                    manual_delete=True,
                    events_snapshots_dir=settings.events_snapshots_dir,
                    album_dir=settings.album_dir,
                )
        except ValueError:
            continue
    return {"deleted": deleted_count, "skipped_protected": skipped_protected}


@app.post("/api/media/batch-download", dependencies=[Depends(require_auth)])
async def api_batch_download(
    payload: BatchMediaRequest,
    background_tasks: BackgroundTasks,
) -> FileResponse:
    valid_paths: list[Path] = []
    seen: set[Path] = set()
    for item in payload.items:
        try:
            path = resolve_media_path(item.media_type, item.filename)
        except ValueError:
            continue
        if path.is_file() and path not in seen:
            seen.add(path)
            valid_paths.append(path)

    if not valid_paths:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No valid files found")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
        tmp_path = Path(tmp.name)

    with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_STORED) as zf:
        for file_path in valid_paths:
            zf.write(file_path, arcname=file_path.name)

    background_tasks.add_task(tmp_path.unlink, missing_ok=True)
    return FileResponse(
        tmp_path,
        filename="birdcam_media.zip",
        media_type="application/zip",
    )


@app.get("/api/media/{media_type}/{filename}", dependencies=[Depends(require_auth)])
async def api_get_media_file(
    media_type: MediaType,
    filename: str,
    download: bool = False,
) -> FileResponse:
    try:
        path = resolve_media_path(media_type, filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    if download:
        return FileResponse(path, filename=path.name)
    return FileResponse(path)


@app.delete("/api/media/{media_type}/{filename}", dependencies=[Depends(require_auth)])
async def api_delete_media_file(
    media_type: MediaType,
    filename: str,
    force: bool = False,
) -> dict[str, str]:
    if (
        not force
        and media_type in ("event_snapshots", "event_recordings")
        and event_db.is_media_protected_from_manual_delete(filename)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Last remaining record of this species is protected",
        )

    try:
        deleted = delete_media(media_type, filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    if media_type in ("snapshots", "recordings"):
        event_db.remove_gallery_link(f"{media_type}/{filename}")
    else:
        event_db.unlink_media_file(
            filename,
            manual_delete=True,
            events_snapshots_dir=settings.events_snapshots_dir,
            album_dir=settings.album_dir,
        )
    return {"status": "deleted", "filename": filename}


@app.post("/api/webrtc", dependencies=[Depends(require_auth)])
async def api_webrtc(request: Request) -> Response:
    sdp_offer = await request.body()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"{settings.go2rtc_url}/api/webrtc",
                params={"src": "birdcam"},
                content=sdp_offer,
                headers={"Content-Type": "application/sdp"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stream engine is offline",
        ) from exc

    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type="application/sdp",
    )


@app.websocket("/api/ws")
async def api_ws_stream(websocket: WebSocket) -> None:
    cookie_token = websocket.cookies.get("birdcam_session")
    if not cookie_token or cookie_token != _build_token(settings.app_password):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()

    ws_target = settings.go2rtc_url.replace("http://", "ws://").replace("https://", "wss://")
    target_url = f"{ws_target}/api/ws?src=birdcam"

    try:
        async with websockets.connect(target_url) as upstream:

            async def client_to_upstream() -> None:
                with contextlib.suppress(WebSocketDisconnect):
                    while True:
                        msg = await websocket.receive()
                        if msg["type"] == "websocket.disconnect":
                            break
                        if "text" in msg and msg["text"] is not None:
                            await upstream.send(msg["text"])
                        elif "bytes" in msg and msg["bytes"] is not None:
                            await upstream.send(msg["bytes"])

            async def upstream_to_client() -> None:
                with contextlib.suppress(Exception):
                    async for message in upstream:
                        if isinstance(message, bytes):
                            await websocket.send_bytes(message)
                        else:
                            await websocket.send_text(message)

            tasks = [
                asyncio.create_task(client_to_upstream()),
                asyncio.create_task(upstream_to_client()),
            ]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
    except Exception:
        pass
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()
