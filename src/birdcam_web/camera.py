import asyncio
import base64
import contextlib
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from birdcam_web.config import settings
from birdcam_web.storage import MediaItem, enforce_gallery_quota

DEMO_FALLBACK_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////"
    "////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
)


class CameraService:
    def __init__(self) -> None:
        self._rec_process: asyncio.subprocess.Process | None = None
        self._rec_path: Path | None = None
        self._rec_started_at: datetime | None = None
        self._auto_clip_lock = asyncio.Lock()

    @property
    def is_recording(self) -> bool:
        return self._rec_process is not None and self._rec_process.returncode is None

    async def _is_go2rtc_online(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{settings.go2rtc_url}/api/streams")
                return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def get_status(self) -> dict[str, Any]:
        go2rtc_online = await self._is_go2rtc_online()
        camera_online = True if settings.camera_mode == "demo" else go2rtc_online

        return {
            "mode": settings.camera_mode,
            "camera_online": camera_online,
            "go2rtc_online": go2rtc_online,
            "is_recording": self.is_recording,
            "recording_filename": (self._rec_path.name if self.is_recording and self._rec_path else None),
            "recording_started_at": (
                self._rec_started_at.isoformat() if self.is_recording and self._rec_started_at else None
            ),
        }

    async def capture_frame_bytes(self) -> bytes:
        image_bytes: bytes | None = None
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    f"{settings.go2rtc_url}/api/frame.jpeg",
                    params={"src": "birdcam"},
                )
                if response.status_code == 200 and response.content:
                    image_bytes = response.content
        except httpx.HTTPError:
            image_bytes = None

        if image_bytes is None:
            if settings.camera_mode == "demo":
                return DEMO_FALLBACK_JPEG
            raise RuntimeError("Camera stream is unavailable or sleeping")
        return image_bytes

    async def take_snapshot(self) -> MediaItem:
        now = datetime.now(tz=UTC)
        timestamp = now.strftime("%Y%m%d_%H%M%S_%f")[:19]
        filename = f"snap_{timestamp}.jpg"
        settings.gallery_snapshots_dir.mkdir(parents=True, exist_ok=True)
        output_path = settings.gallery_snapshots_dir / filename

        image_bytes = await self.capture_frame_bytes()
        output_path.write_bytes(image_bytes)
        enforce_gallery_quota()

        stat = output_path.stat()
        return MediaItem(
            filename=filename,
            media_type="snapshots",
            size_bytes=stat.st_size,
            created_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
            url=f"/api/media/snapshots/{filename}",
        )

    def save_event_snapshot(self, jpeg_bytes: bytes, prefix: str = "ev") -> tuple[str, int]:
        now = datetime.now(tz=UTC)
        timestamp = now.strftime("%Y%m%d_%H%M%S_%f")[:19]
        filename = f"{prefix}_{timestamp}.jpg"
        settings.events_snapshots_dir.mkdir(parents=True, exist_ok=True)
        output_path = settings.events_snapshots_dir / filename
        output_path.write_bytes(jpeg_bytes)
        return filename, output_path.stat().st_size

    async def record_event_clip(self, duration_sec: int = 15) -> tuple[str, int] | None:
        if self._auto_clip_lock.locked():
            return None

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin or not await self._is_go2rtc_online():
            return None

        async with self._auto_clip_lock:
            now = datetime.now(tz=UTC)
            timestamp = now.strftime("%Y%m%d_%H%M%S")
            filename = f"ev_clip_{timestamp}.mp4"
            settings.events_recordings_dir.mkdir(parents=True, exist_ok=True)
            output_path = settings.events_recordings_dir / filename

            cmd = [
                ffmpeg_bin,
                "-y",
                "-rtsp_transport",
                "tcp",
                "-i",
                "rtsp://127.0.0.1:8554/birdcam",
                "-t",
                str(duration_sec),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output_path),
            ]

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=duration_sec + 10.0)

            if proc.returncode is None:
                proc.terminate()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(proc.wait(), timeout=3.0)

            if not output_path.is_file() or output_path.stat().st_size == 0:
                output_path.unlink(missing_ok=True)
                return None

            return filename, output_path.stat().st_size

    async def start_recording(self) -> dict[str, Any]:
        if self.is_recording:
            raise RuntimeError("Recording is already in progress")

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is not installed on this system")

        settings.gallery_recordings_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S")
        filename = f"rec_{timestamp}.mp4"
        output_path = settings.gallery_recordings_dir / filename

        go2rtc_online = await self._is_go2rtc_online()

        if go2rtc_online:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-rtsp_transport",
                "tcp",
                "-i",
                "rtsp://127.0.0.1:8554/birdcam",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        elif settings.camera_mode == "demo":
            cmd = [
                ffmpeg_bin,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=640x360:rate=15",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=44100",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        else:
            raise RuntimeError("Camera stream is unavailable or sleeping")

        self._rec_process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self._rec_path = output_path
        self._rec_started_at = datetime.now(tz=UTC)

        return {
            "status": "recording",
            "filename": filename,
            "started_at": self._rec_started_at.isoformat(),
        }

    async def stop_recording(self) -> MediaItem:
        if not self.is_recording or self._rec_process is None or self._rec_path is None:
            raise RuntimeError("No active recording")

        proc = self._rec_process
        output_path = self._rec_path

        try:
            if proc.stdin is not None:
                proc.stdin.write(b"q\n")
                await proc.stdin.drain()
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            proc.terminate()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=3.0)
        finally:
            self._rec_process = None
            self._rec_path = None
            self._rec_started_at = None

        if not output_path.is_file() or output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
            raise RuntimeError("Recording failed or produced an empty file")

        enforce_gallery_quota()
        stat = output_path.stat()
        return MediaItem(
            filename=output_path.name,
            media_type="recordings",
            size_bytes=stat.st_size,
            created_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
            url=f"/api/media/recordings/{output_path.name}",
        )

    async def shutdown(self) -> None:
        if self.is_recording:
            with contextlib.suppress(RuntimeError):
                await self.stop_recording()


camera_service = CameraService()
