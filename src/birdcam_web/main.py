from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from birdcam_web.auth import (
    clear_session_cookie,
    is_authenticated,
    set_session_cookie,
    verify_password,
)
from birdcam_web.camera import camera_service
from birdcam_web.config import settings
from birdcam_web.i18n import get_lang, get_translations
from birdcam_web.storage import (
    MediaType,
    delete_media,
    get_storage_stats,
    list_media,
    resolve_media_path,
)

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def require_auth(request: Request) -> None:
    if not is_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings.snapshots_dir.mkdir(parents=True, exist_ok=True)
    settings.recordings_dir.mkdir(parents=True, exist_ok=True)
    yield
    await camera_service.shutdown()


app = FastAPI(title="Birdcam Web", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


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
    return {
        "camera": await camera_service.get_status(),
        "storage": get_storage_stats(),
    }


@app.get("/api/media", dependencies=[Depends(require_auth)])
async def api_media() -> dict[str, list[dict[str, Any]]]:
    return {
        "snapshots": [asdict(item) for item in list_media("snapshots")],
        "recordings": [asdict(item) for item in list_media("recordings")],
    }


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
async def api_delete_media_file(media_type: MediaType, filename: str) -> dict[str, str]:
    try:
        deleted = delete_media(media_type, filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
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
