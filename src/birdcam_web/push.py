from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import math
import os
import struct
import time
import zlib
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from birdcam_web.config import settings
from birdcam_web.db import EventDB

logger = logging.getLogger(__name__)

DEFAULT_VAPID_SUB = "mailto:birdcam.feeder@gmail.com"
PUSH_PREVIEW_TTL_SEC = 86400


def build_push_preview_sig(event_id: int, exp: int, secret: str) -> str:
    msg = f"push-preview:{event_id}:{exp}".encode("ascii")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:32]


def build_push_preview_url(
    event_id: int,
    secret: str,
    ttl_sec: int = PUSH_PREVIEW_TTL_SEC,
) -> str:
    exp = int(time.time()) + ttl_sec
    sig = build_push_preview_sig(event_id, exp, secret)
    return f"/api/push/preview/{event_id}?exp={exp}&sig={sig}"


def verify_push_preview_sig(event_id: int, exp: int, sig: str, secret: str) -> bool:
    if exp < int(time.time()):
        return False
    expected = build_push_preview_sig(event_id, exp, secret)
    return hmac.compare_digest(expected, sig)


@lru_cache(maxsize=1)
def get_monochrome_badge_png() -> bytes:
    """Генерирует 72x72 прозрачный PNG с белым силуэтом птицы для статус-бара Android."""
    size = 72
    rows: list[bytes] = []

    def seg_dist(
        px: float,
        py: float,
        ax: float,
        ay: float,
        bx: float,
        by: float,
    ) -> float:
        vx, vy = bx - ax, by - ay
        wx, wy = px - ax, py - ay
        denom = vx * vx + vy * vy
        t_val = max(0.0, min(1.0, (wx * vx + wy * vy) / denom)) if denom > 0 else 0.0
        return math.hypot(px - (ax + t_val * vx), py - (ay + t_val * vy))

    for y_px in range(size):
        row = bytearray()
        ny = (y_px + 0.5) / size * 2.0 - 1.0
        for x_px in range(size):
            nx = (x_px + 0.5) / size * 2.0 - 1.0

            d_head = math.hypot(nx - 0.28, ny + 0.30) - 0.23

            bx, by = nx + 0.06, ny - 0.08
            along = bx * 0.743 - by * 0.669
            perp = bx * 0.669 + by * 0.743
            d_body = (math.hypot(along / 0.43, perp / 0.29) - 1.0) * 0.34

            t_beak = max(0.0, min(1.0, (nx - 0.40) / 0.28))
            beak_r = 0.075 * (1.0 - 0.82 * t_beak)
            d_beak = math.hypot(nx - (0.40 + t_beak * 0.28), ny + 0.29) - beak_r

            d_tail = seg_dist(nx, ny, -0.30, 0.26, -0.72, 0.52) - 0.085

            sdf_px = min(d_head, d_body, d_beak, d_tail) * (size / 2.0)
            alpha = int(max(0.0, min(1.0, 0.5 - sdf_px)) * 255.0)
            row.extend((255, 255, 255, alpha))
        rows.append(bytes(row))

    def png_chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + r for r in rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(raw, 9))
        + png_chunk(b"IEND", b"")
    )


class PushService:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.private_key_path = data_dir / "vapid_private.pem"
        self.public_key_path = data_dir / "vapid_public.txt"
        self._public_key: str | None = None
        self.vapid_sub = os.getenv("BIRDCAM_VAPID_SUB", DEFAULT_VAPID_SUB).strip()

    def ensure_keys(self) -> str:
        if self._public_key:
            return self._public_key

        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self.private_key_path.is_file() and self.public_key_path.is_file():
            self._public_key = self.public_key_path.read_text(encoding="utf-8").strip()
            return self._public_key

        private_key = ec.generate_private_key(ec.SECP256R1())
        pem_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        pub_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.X962,
            format=serialization.PublicFormat.UncompressedPoint,
        )
        pub_b64 = base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii")

        self.private_key_path.write_bytes(pem_bytes)
        self.public_key_path.write_text(pub_b64, encoding="utf-8")
        self._public_key = pub_b64
        return pub_b64

    def _send_sync(self, event: dict[str, Any], db: EventDB) -> None:
        self.ensure_keys()
        subs = db.list_push_subscriptions()
        if not subs:
            return

        conf_raw = event.get("confidence")
        pct = f" ({round(float(conf_raw) * 100)}%)" if conf_raw else ""

        raw_id = event.get("id")
        event_id = int(raw_id) if raw_id is not None else None
        has_photo = bool(event.get("snapshot_file") or event.get("clean_snapshot_file") or event.get("snapshot_url"))
        image_url = (
            build_push_preview_url(event_id, settings.app_password) if (event_id is not None and has_photo) else None
        )

        ts_ms = int(time.time() * 1000)
        created_raw = event.get("created_at")
        if isinstance(created_raw, str):
            with contextlib.suppress(ValueError):
                ts_ms = int(datetime.fromisoformat(created_raw).timestamp() * 1000)

        target_url = f"/?view=events&event_id={event_id}" if event_id else "/?view=events"
        tag = f"birdcam-event-{event_id}" if event_id else f"birdcam-visit-{ts_ms}"

        for sub in subs:
            is_ru = sub.get("lang") == "ru"
            species = (event.get("species_ru") if is_ru else event.get("species_en")) or "Bird"
            title = f"🐦 {species}{pct}"
            body = (
                "Новый гость на кормушке! Нажмите, чтобы посмотреть."
                if is_ru
                else "New visitor at the feeder! Tap to view."
            )
            action_title = "👀 Открыть визит" if is_ru else "👀 View visit"

            payload_data: dict[str, Any] = {
                "title": title,
                "body": body,
                "icon": "/static/icon.png",
                "badge": "/api/push/badge.png",
                "url": target_url,
                "event_id": event_id,
                "tag": tag,
                "timestamp": ts_ms,
                "action_title": action_title,
            }
            if image_url:
                payload_data["image"] = image_url

            subscription_info = {
                "endpoint": sub["endpoint"],
                "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
            }

            try:
                webpush(
                    subscription_info=subscription_info,
                    data=json.dumps(payload_data),
                    vapid_private_key=str(self.private_key_path),
                    vapid_claims={"sub": self.vapid_sub},
                    ttl=3600,
                    headers={"Urgency": "high"},
                    timeout=10,
                )
            except WebPushException as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                resp_body = exc.response.text if exc.response is not None else ""
                if status_code in (404, 410) or (status_code == 403 and "VapidPkHashMismatch" in resp_body):
                    db.remove_push_subscription(sub["endpoint"])
                    logger.info("Removed stale push subscription (%s)", status_code)
                else:
                    logger.warning(
                        "Web push failed (%s): %s | body=%s",
                        status_code,
                        exc,
                        resp_body,
                    )
            except Exception as exc:
                logger.warning("Unexpected push error: %s", exc)

    async def notify_bird_event(self, event: dict[str, Any], db: EventDB) -> None:
        await asyncio.to_thread(self._send_sync, event, db)
