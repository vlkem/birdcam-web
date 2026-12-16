from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from birdcam_web.config import settings

MediaType = Literal["snapshots", "recordings"]

ALLOWED_EXTENSIONS: dict[MediaType, set[str]] = {
    "snapshots": {".jpg", ".jpeg", ".png"},
    "recordings": {".mp4", ".mkv"},
}


@dataclass(slots=True)
class MediaItem:
    filename: str
    media_type: MediaType
    size_bytes: int
    created_at: str
    url: str


def _get_media_dir(media_type: MediaType) -> Path:
    return settings.snapshots_dir if media_type == "snapshots" else settings.recordings_dir


def resolve_media_path(media_type: MediaType, filename: str) -> Path:
    safe_name = Path(filename).name
    if safe_name != filename or safe_name in {"", ".", ".."}:
        raise ValueError("Invalid filename")

    base_dir = _get_media_dir(media_type).resolve()
    target = (base_dir / safe_name).resolve()
    if target.parent != base_dir:
        raise ValueError("Path traversal detected")
    return target


def list_media(media_type: MediaType) -> list[MediaItem]:
    directory = _get_media_dir(media_type)
    if not directory.exists():
        return []

    allowed = ALLOWED_EXTENSIONS[media_type]
    items: list[tuple[float, MediaItem]] = []

    for path in directory.iterdir():
        if not path.is_file() or path.suffix.lower() not in allowed:
            continue
        stat = path.stat()
        created_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat()
        items.append(
            (
                stat.st_mtime,
                MediaItem(
                    filename=path.name,
                    media_type=media_type,
                    size_bytes=stat.st_size,
                    created_at=created_at,
                    url=f"/api/media/{media_type}/{path.name}",
                ),
            )
        )

    items.sort(key=lambda entry: entry[0], reverse=True)
    return [item for _, item in items]


def _all_media_files() -> list[tuple[float, int, Path]]:
    files: list[tuple[float, int, Path]] = []
    for media_type in ("snapshots", "recordings"):
        directory = _get_media_dir(media_type)
        if not directory.exists():
            continue
        allowed = ALLOWED_EXTENSIONS[media_type]
        for path in directory.iterdir():
            if path.is_file() and path.suffix.lower() in allowed:
                stat = path.stat()
                files.append((stat.st_mtime, stat.st_size, path))
    return files


def get_storage_stats() -> dict[str, int | float]:
    files = _all_media_files()
    used_bytes = sum(size for _, size, _ in files)
    max_bytes = int(settings.max_storage_gb * (1024**3))
    used_percent = round((used_bytes / max_bytes) * 100, 2) if max_bytes > 0 else 0.0

    return {
        "used_bytes": used_bytes,
        "max_bytes": max_bytes,
        "used_mb": round(used_bytes / (1024**2), 2),
        "max_gb": settings.max_storage_gb,
        "used_percent": min(used_percent, 100.0),
        "total_files": len(files),
    }


def enforce_quota() -> list[str]:
    """Delete oldest media files until total storage fits within MAX_STORAGE_GB."""
    max_bytes = int(settings.max_storage_gb * (1024**3))
    files = _all_media_files()
    total_bytes = sum(size for _, size, _ in files)

    if total_bytes <= max_bytes:
        return []

    # Sort oldest first
    files.sort(key=lambda entry: entry[0])
    deleted: list[str] = []

    for _, size, path in files:
        if total_bytes <= max_bytes:
            break
        try:
            path.unlink()
            total_bytes -= size
            deleted.append(path.name)
        except OSError:
            continue

    return deleted


def delete_media(media_type: MediaType, filename: str) -> bool:
    path = resolve_media_path(media_type, filename)
    if not path.is_file():
        return False
    path.unlink()
    return True
