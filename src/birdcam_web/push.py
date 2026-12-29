from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from birdcam_web.db import EventDB

logger = logging.getLogger(__name__)

DEFAULT_VAPID_SUB = "mailto:birdcam.feeder@gmail.com"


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

        pct = f" ({round(event['confidence'] * 100)}%)" if event.get("confidence") else ""
        snapshot_url = event.get("snapshot_url")

        for sub in subs:
            is_ru = sub.get("lang") == "ru"
            species = (event.get("species_ru") if is_ru else event.get("species_en")) or "Bird"
            title = f"🐦 {species}{pct}"
            body = (
                "Новый гость на кормушке! Нажмите, чтобы посмотреть."
                if is_ru
                else "New visitor at the feeder! Tap to view."
            )

            payload_data: dict[str, Any] = {
                "title": title,
                "body": body,
                "icon": "/static/icon.png",
                "badge": "/static/icon.png",
                "url": "/?view=events",
            }
            if snapshot_url:
                payload_data["image"] = snapshot_url

            subscription_info = {
                "endpoint": sub["endpoint"],
                "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
            }

            try:
                webpush(
                    subscription_info=subscription_info,
                    data=json.dumps(payload_data),
                    vapid_private_key=str(self.private_key_path),
                    # Новый словарь на каждой итерации, т.к. pywebpush мутирует поле "aud"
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
