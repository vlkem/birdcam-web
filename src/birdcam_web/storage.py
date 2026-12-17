import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from birdcam_web.config import settings

MediaType = Literal[
    "snapshots",
    "recordings",
    "event_snapshots",
    "event_recordings",
    "album",
]

ALLOWED_EXTENSIONS: dict[MediaType, set[str]] = {
    "snapshots": {".jpg", ".jpeg", ".png"},
    "recordings": {".mp4", ".mkv"},
    "event_snapshots": {".jpg", ".jpeg", ".png"},
    "event_recordings": {".mp4", ".mkv"},
    "album": {".jpg", ".jpeg", ".png"},
}

_FAILED_THUMB_VIDEOS: set[str] = set()


@dataclass(slots=True)
class MediaItem:
    filename: str
    media_type: MediaType
    size_bytes: int
    created_at: str
    url: str
    thumb_url: str | None = None


def ensure_storage_dirs() -> None:
    for directory in (
        settings.gallery_snapshots_dir,
        settings.gallery_recordings_dir,
        settings.events_snapshots_dir,
        settings.events_recordings_dir,
        settings.album_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def _get_media_dir(media_type: MediaType) -> Path:
    mapping: dict[MediaType, Path] = {
        "snapshots": settings.gallery_snapshots_dir,
        "recordings": settings.gallery_recordings_dir,
        "event_snapshots": settings.events_snapshots_dir,
        "event_recordings": settings.events_recordings_dir,
        "album": settings.album_dir,
    }
    return mapping[media_type]


def resolve_media_path(media_type: MediaType, filename: str) -> Path:
    safe_name = Path(filename).name
    if safe_name != filename or safe_name in {"", ".", ".."}:
        raise ValueError("Invalid filename")

    base_dir = _get_media_dir(media_type).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    target = (base_dir / safe_name).resolve()
    if target.parent != base_dir:
        raise ValueError("Path traversal detected")
    return target


def _sidecar_thumb_path(video_path: Path) -> Path:
    return video_path.parent / f"{video_path.stem}.thumb.jpg"


def generate_video_thumbnail(video_path: Path) -> Path | None:
    if not video_path.is_file() or video_path.stat().st_size < 1024:
        return None

    thumb_path = _sidecar_thumb_path(video_path)
    if thumb_path.is_file():
        return thumb_path

    if video_path.name in _FAILED_THUMB_VIDEOS:
        return None

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None

    cmd = [
        ffmpeg_bin,
        "-y",
        "-ss",
        "00:00:00.150",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale=480:-2",
        "-q:v",
        "4",
        str(thumb_path),
    ]
    try:
        subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=4.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        _FAILED_THUMB_VIDEOS.add(video_path.name)
        thumb_path.unlink(missing_ok=True)
        return None

    if thumb_path.is_file() and thumb_path.stat().st_size > 0:
        return thumb_path

    _FAILED_THUMB_VIDEOS.add(video_path.name)
    thumb_path.unlink(missing_ok=True)
    return None


def list_media(media_type: Literal["snapshots", "recordings"]) -> list[MediaItem]:
    directory = _get_media_dir(media_type)
    if not directory.exists():
        return []

    allowed = ALLOWED_EXTENSIONS[media_type]
    items: list[tuple[float, MediaItem]] = []

    for path in directory.iterdir():
        if not path.is_file() or path.suffix.lower() not in allowed:
            continue
        if path.name.endswith(".thumb.jpg"):
            continue
        stat = path.stat()
        created_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat()

        thumb_url: str | None = None
        if media_type == "recordings":
            thumb = _sidecar_thumb_path(path)
            if not thumb.is_file():
                generate_video_thumbnail(path)
            if thumb.is_file():
                thumb_url = f"/api/media/recordings/{thumb.name}"

        items.append(
            (
                stat.st_mtime,
                MediaItem(
                    filename=path.name,
                    media_type=media_type,
                    size_bytes=stat.st_size,
                    created_at=created_at,
                    url=f"/api/media/{media_type}/{path.name}",
                    thumb_url=thumb_url,
                ),
            )
        )

    items.sort(key=lambda entry: entry[0], reverse=True)
    return [item for _, item in items]


def _collect_zone_files(types: tuple[MediaType, ...]) -> list[tuple[float, int, Path]]:
    files: list[tuple[float, int, Path]] = []
    for media_type in types:
        directory = _get_media_dir(media_type)
        if not directory.exists():
            continue
        allowed = ALLOWED_EXTENSIONS[media_type]
        for path in directory.iterdir():
            if path.is_file() and path.suffix.lower() in allowed and not path.name.endswith(".thumb.jpg"):
                stat = path.stat()
                sidecar = _sidecar_thumb_path(path)
                extra = sidecar.stat().st_size if sidecar.is_file() else 0
                files.append((stat.st_mtime, stat.st_size + extra, path))
    return files


def get_storage_stats() -> dict[str, int | float]:
    gallery_files = _collect_zone_files(("snapshots", "recordings"))
    event_files = _collect_zone_files(("event_snapshots", "event_recordings"))
    album_files = _collect_zone_files(("album",))

    gallery_bytes = sum(size for _, size, _ in gallery_files)
    event_bytes = sum(size for _, size, _ in event_files)
    album_bytes = sum(size for _, size, _ in album_files)

    used_bytes = gallery_bytes + event_bytes + album_bytes
    max_bytes = int(settings.max_storage_gb * (1024**3))
    used_percent = round((used_bytes / max_bytes) * 100, 2) if max_bytes > 0 else 0.0

    return {
        "used_bytes": used_bytes,
        "max_bytes": max_bytes,
        "used_mb": round(used_bytes / (1024**2), 2),
        "gallery_mb": round(gallery_bytes / (1024**2), 2),
        "events_mb": round(event_bytes / (1024**2), 2),
        "max_gb": settings.max_storage_gb,
        "used_percent": min(used_percent, 100.0),
        "total_files": len(gallery_files) + len(event_files),
    }


def _enforce_zone_quota(
    types: tuple[MediaType, ...],
    max_bytes: int,
    protected_files: set[str] | None = None,
) -> list[str]:
    protected = protected_files or set()
    files = _collect_zone_files(types)
    total_bytes = sum(size for _, size, _ in files)
    if total_bytes <= max_bytes:
        return []

    files.sort(key=lambda entry: entry[0])
    deleted: list[str] = []

    for _, size, path in files:
        if total_bytes <= max_bytes:
            break
        if path.name in protected:
            continue
        try:
            path.unlink()
            _sidecar_thumb_path(path).unlink(missing_ok=True)
            total_bytes -= size
            deleted.append(path.name)
        except OSError:
            continue

    return deleted


def enforce_gallery_quota() -> list[str]:
    gallery_ratio = max(0.1, 1.0 - settings.events_quota_ratio)
    max_bytes = int(settings.max_storage_gb * gallery_ratio * (1024**3))
    return _enforce_zone_quota(("snapshots", "recordings"), max_bytes)


def enforce_events_quota(protected_files: set[str] | None = None) -> list[str]:
    max_bytes = int(settings.max_storage_gb * settings.events_quota_ratio * (1024**3))
    return _enforce_zone_quota(("event_snapshots", "event_recordings"), max_bytes, protected_files)


def promote_event_to_gallery(
    media_type: Literal["event_snapshots", "event_recordings"],
    filename: str,
) -> MediaItem:
    src_path = resolve_media_path(media_type, filename)
    if not src_path.is_file():
        raise FileNotFoundError("Source event file not found")

    target_type: Literal["snapshots", "recordings"] = "snapshots" if media_type == "event_snapshots" else "recordings"
    target_name = f"fav_{src_path.name}"
    dst_path = resolve_media_path(target_type, target_name)

    if not dst_path.exists():
        shutil.copy2(src_path, dst_path)
        if target_type == "recordings":
            generate_video_thumbnail(dst_path)
        enforce_gallery_quota()

    thumb_url: str | None = None
    if target_type == "recordings":
        thumb = generate_video_thumbnail(dst_path)
        if thumb is not None:
            thumb_url = f"/api/media/recordings/{thumb.name}"

    stat = dst_path.stat()
    return MediaItem(
        filename=dst_path.name,
        media_type=target_type,
        size_bytes=stat.st_size,
        created_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
        url=f"/api/media/{target_type}/{dst_path.name}",
        thumb_url=thumb_url,
    )


def delete_media(media_type: MediaType, filename: str) -> bool:
    path = resolve_media_path(media_type, filename)
    if not path.is_file():
        return False
    path.unlink()
    _sidecar_thumb_path(path).unlink(missing_ok=True)
    _FAILED_THUMB_VIDEOS.discard(filename)
    return True


def migrate_legacy_storage(known_event_files: set[str]) -> None:
    """One-time migration from flat data/snapshots & data/recordings into isolated zones."""
    ensure_storage_dirs()
    legacy_snaps = settings.data_dir / "snapshots"
    legacy_recs = settings.data_dir / "recordings"

    if legacy_snaps.is_dir():
        for path in list(legacy_snaps.iterdir()):
            if not path.is_file():
                continue
            dst_dir = (
                settings.events_snapshots_dir if path.name in known_event_files else settings.gallery_snapshots_dir
            )
            dst = dst_dir / path.name
            if not dst.exists():
                shutil.move(str(path), str(dst))

    if legacy_recs.is_dir():
        for path in list(legacy_recs.iterdir()):
            if not path.is_file():
                continue
            dst_dir = (
                settings.events_recordings_dir if path.name in known_event_files else settings.gallery_recordings_dir
            )
            dst = dst_dir / path.name
            if not dst.exists():
                shutil.move(str(path), str(dst))
