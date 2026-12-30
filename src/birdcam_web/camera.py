import asyncio
import contextlib
import io
import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageDraw

from birdcam_web.config import settings
from birdcam_web.storage import MediaItem, enforce_gallery_quota, generate_video_thumbnail

_DEMO_FRAME_CACHE: bytes | None = None


def _get_demo_fallback_jpeg() -> bytes:
    """Render a clean 640x360 winter feeder demo frame instead of a 1x1 pixel."""
    global _DEMO_FRAME_CACHE
    if _DEMO_FRAME_CACHE is not None:
        return _DEMO_FRAME_CACHE

    img = Image.new("RGB", (640, 360), (26, 42, 68))
    draw = ImageDraw.Draw(img)

    # Sky & snowy background
    draw.rectangle([0, 0, 640, 260], fill=(32, 52, 82))
    draw.rectangle([0, 260, 640, 360], fill=(208, 222, 236))

    # Wooden feeder tray & roof
    draw.rectangle([130, 255, 510, 276], fill=(108, 76, 48))
    draw.rectangle([155, 72, 172, 255], fill=(90, 62, 40))
    draw.rectangle([468, 72, 485, 255], fill=(90, 62, 40))
    draw.polygon([(105, 82), (320, 24), (535, 82)], fill=(126, 88, 56))

    # Stylized bird perched on feeder center
    draw.ellipse([255, 145, 385, 248], fill=(234, 198, 68))
    draw.polygon([(235, 195), (275, 165), (280, 228)], fill=(64, 82, 104))
    draw.rectangle([314, 152, 332, 246], fill=(20, 24, 32))
    draw.ellipse([292, 104, 356, 162], fill=(20, 24, 32))
    draw.ellipse([312, 122, 346, 150], fill=(244, 247, 250))
    draw.polygon([(354, 128), (374, 134), (354, 140)], fill=(45, 52, 64))
    draw.line([(306, 245), (302, 258)], fill=(40, 46, 56), width=3)
    draw.line([(336, 245), (340, 258)], fill=(40, 46, 56), width=3)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    _DEMO_FRAME_CACHE = buf.getvalue()
    return _DEMO_FRAME_CACHE


class CameraService:
    def __init__(self) -> None:
        self._rec_process: asyncio.subprocess.Process | None = None
        self._rec_path: Path | None = None
        self._rec_started_at: datetime | None = None
        self._event_clip_process: asyncio.subprocess.Process | None = None
        self._event_clip_path: Path | None = None
        self._auto_clip_lock = asyncio.Lock()
        self._cam_probe_cache: tuple[float, bool] | None = None
        self._last_go2rtc_bytes: int = 0
        self._last_go2rtc_progress_at: float = -999.0

    @property
    def is_recording(self) -> bool:
        return self._rec_process is not None and self._rec_process.returncode is None

    @property
    def is_event_clip_recording(self) -> bool:
        return self._event_clip_process is not None and self._event_clip_process.returncode is None

    @staticmethod
    def _extract_producer_bytes(producers: list[Any]) -> int:
        total = 0
        for p in producers:
            if not isinstance(p, dict):
                continue
            p_bytes = int(p.get("recv") or p.get("bytes_recv") or 0)
            r_bytes = 0
            for r in p.get("receivers") or []:
                if isinstance(r, dict):
                    r_bytes += int(r.get("bytes") or r.get("packets") or 0)
            total += max(p_bytes, r_bytes)
        return total

    async def _get_go2rtc_state(self) -> tuple[bool, bool]:
        """Return (go2rtc_online, has_flowing_stream_producer)."""
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{settings.go2rtc_url}/api/streams")
                if response.status_code != 200:
                    return False, False
                data = response.json()
                stream = data.get("birdcam") or {}
                producers = stream.get("producers") or []

                now = time.monotonic()
                total_bytes = self._extract_producer_bytes(producers)
                if total_bytes == 0:
                    self._last_go2rtc_bytes = 0
                elif total_bytes != self._last_go2rtc_bytes:
                    self._last_go2rtc_bytes = total_bytes
                    self._last_go2rtc_progress_at = now

                active = total_bytes > 0 and (now - self._last_go2rtc_progress_at) < 4.0
                return True, active
        except (httpx.HTTPError, ValueError):
            return False, False

    async def _is_go2rtc_online(self) -> bool:
        go2rtc_online, _ = await self._get_go2rtc_state()
        return go2rtc_online

    def _get_camera_endpoint(self) -> tuple[str, int] | None:
        raw = settings.camera_rtsp_url.strip()
        if not raw:
            return None
        raw = raw.removeprefix("ffmpeg:")
        raw = raw.split("#", 1)[0]
        parsed = urlsplit(raw)
        if not parsed.hostname:
            return None
        return parsed.hostname, parsed.port or 554

    async def is_camera_reachable(self, force: bool = False) -> bool:
        if settings.camera_mode == "demo":
            return True
        now = time.monotonic()
        if not force and self._cam_probe_cache is not None and (now - self._cam_probe_cache[0]) < 2.5:
            return self._cam_probe_cache[1]
        endpoint = self._get_camera_endpoint()
        if endpoint is None:
            return False
        host, port = endpoint
        reachable = False
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=1.5)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            reachable = True
        except (OSError, TimeoutError):
            reachable = False
        self._cam_probe_cache = (time.monotonic(), reachable)
        return reachable

    async def get_status(self) -> dict[str, Any]:
        go2rtc_online, stream_active = await self._get_go2rtc_state()
        if settings.camera_mode == "demo":
            camera_online = True
        elif stream_active:
            camera_online = True
        else:
            camera_online = go2rtc_online and await self.is_camera_reachable()

        return {
            "mode": settings.camera_mode,
            "camera_online": camera_online,
            "go2rtc_online": go2rtc_online,
            "is_recording": self.is_recording,
            "is_event_recording": self.is_event_clip_recording,
            "recording_filename": (self._rec_path.name if self.is_recording and self._rec_path else None),
            "recording_started_at": (
                self._rec_started_at.isoformat() if self.is_recording and self._rec_started_at else None
            ),
        }

    async def capture_frame_bytes(self) -> bytes:
        if settings.camera_mode != "demo":
            _, stream_active = await self._get_go2rtc_state()
            if not stream_active and not await self.is_camera_reachable():
                raise RuntimeError("Camera stream is unavailable or sleeping")

        image_bytes: bytes | None = None
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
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
                return _get_demo_fallback_jpeg()
            self._cam_probe_cache = (time.monotonic(), False)
            self._last_go2rtc_progress_at = -999.0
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

    async def start_event_clip(self, max_duration_sec: int = 75) -> Path | None:
        """Start dynamic RTSP clip capture immediately when a bird lands."""
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin or not await self._is_go2rtc_online():
            return None

        async with self._auto_clip_lock:
            if self.is_event_clip_recording:
                return self._event_clip_path

            now = datetime.now(tz=UTC)
            timestamp = now.strftime("%Y%m%d_%H%M%S_%f")[:19]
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
                str(max_duration_sec),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output_path),
            ]

            self._event_clip_process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self._event_clip_path = output_path
            return output_path

    async def stop_event_clip(self) -> tuple[str, int] | None:
        """Gracefully finalize the dynamic event clip after the bird flies away."""
        async with self._auto_clip_lock:
            proc = self._event_clip_process
            output_path = self._event_clip_path
            if proc is None or output_path is None:
                return None

            try:
                if proc.returncode is None:
                    if proc.stdin is not None:
                        proc.stdin.write(b"q\n")
                        await proc.stdin.drain()
                    await asyncio.wait_for(proc.wait(), timeout=8.0)
            except (TimeoutError, BrokenPipeError, ConnectionResetError):
                if proc.returncode is None:
                    proc.terminate()
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
            finally:
                self._event_clip_process = None
                self._event_clip_path = None

            if not output_path.is_file() or output_path.stat().st_size == 0:
                output_path.unlink(missing_ok=True)
                return None

            return output_path.name, output_path.stat().st_size

    async def record_event_clip(
        self,
        duration_sec: int = 15,
        demo_frame_bytes: bytes | None = None,
    ) -> tuple[str, int] | None:
        """Record a fixed-length clip (used for demo simulation)."""
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return None

        if self._auto_clip_lock.locked() or self.is_event_clip_recording:
            return None

        go2rtc_online = await self._is_go2rtc_online()
        if not go2rtc_online and settings.camera_mode != "demo":
            return None

        async with self._auto_clip_lock:
            if self.is_event_clip_recording:
                return None

            now = datetime.now(tz=UTC)
            timestamp = now.strftime("%Y%m%d_%H%M%S_%f")[:19]
            filename = f"ev_clip_{timestamp}.mp4"
            settings.events_recordings_dir.mkdir(parents=True, exist_ok=True)
            output_path = settings.events_recordings_dir / filename
            tmp_frame_path: Path | None = None

            try:
                if go2rtc_online:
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
                else:
                    clip_dur = str(min(max(duration_sec, 3), 5))
                    frame_data = demo_frame_bytes or _get_demo_fallback_jpeg()
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as tmp:
                        tmp.write(frame_data)
                        tmp_frame_path = Path(tmp.name)

                    cmd = [
                        ffmpeg_bin,
                        "-y",
                        "-loop",
                        "1",
                        "-framerate",
                        "15",
                        "-i",
                        str(tmp_frame_path),
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=frequency=660:sample_rate=44100",
                        "-t",
                        clip_dur,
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
            finally:
                if tmp_frame_path is not None:
                    tmp_frame_path.unlink(missing_ok=True)

            if not output_path.is_file() or output_path.stat().st_size == 0:
                output_path.unlink(missing_ok=True)
                return None

            return output_path.name, output_path.stat().st_size

    async def start_recording(self) -> dict[str, Any]:
        if self.is_recording:
            raise RuntimeError("Recording is already in progress")

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is not installed on this system")

        go2rtc_online, stream_active = await self._get_go2rtc_state()
        camera_ready = settings.camera_mode == "demo" or (
            go2rtc_online and (stream_active or await self.is_camera_reachable())
        )
        if not camera_ready:
            raise RuntimeError("Camera stream is unavailable or sleeping")

        settings.gallery_recordings_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S")
        filename = f"rec_{timestamp}.mp4"
        output_path = settings.gallery_recordings_dir / filename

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
        else:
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

        thumb_path = await asyncio.to_thread(generate_video_thumbnail, output_path)
        thumb_url = f"/api/media/recordings/{thumb_path.name}" if thumb_path else None

        enforce_gallery_quota()
        stat = output_path.stat()
        return MediaItem(
            filename=output_path.name,
            media_type="recordings",
            size_bytes=stat.st_size,
            created_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
            url=f"/api/media/recordings/{output_path.name}",
            thumb_url=thumb_url,
        )

    async def shutdown(self) -> None:
        if self.is_recording:
            with contextlib.suppress(RuntimeError):
                await self.stop_recording()
        if self._event_clip_process is not None:
            await self.stop_event_clip()


camera_service = CameraService()
