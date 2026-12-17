from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_password: str = "birdcam123"
    secret_key: str = "dev-secret-key-change-in-production"
    camera_mode: Literal["demo", "rtsp"] = "demo"
    camera_rtsp_url: str = ""
    go2rtc_url: str = "http://127.0.0.1:1984"
    data_dir: Path = Path("data")
    max_storage_gb: float = 10.0
    events_quota_ratio: float = 0.70
    default_lang: Literal["en", "ru"] = "en"

    # AI Detection, Dynamic Clip Recording & Anti-Spam Visit Session settings
    ai_enabled: bool = True
    ai_poll_interval_sec: float = 1.0
    ai_confidence_threshold: float = 0.50
    ai_confirm_frames: int = 2
    ai_session_timeout_sec: float = 45.0
    ai_notify_cooldown_sec: float = 180.0
    ai_auto_clip_sec: int = 15
    ai_clip_tail_sec: float = 7.0
    ai_max_clip_sec: int = 75
    gemini_api_key: str = ""

    @property
    def yolo_model_path(self) -> Path:
        custom = self.data_dir / "models" / "yolo11s.onnx"
        if custom.is_file():
            return custom
        return PACKAGE_DIR / "models" / "yolo11s.onnx"

    @property
    def species_model_path(self) -> Path:
        custom = self.data_dir / "models" / "inat_bird.tflite"
        if custom.is_file():
            return custom
        return PACKAGE_DIR / "models" / "inat_bird.tflite"

    @property
    def species_labels_path(self) -> Path:
        custom = self.data_dir / "models" / "inat_bird_labels.txt"
        if custom.is_file():
            return custom
        return PACKAGE_DIR / "models" / "inat_bird_labels.txt"

    @property
    def gallery_snapshots_dir(self) -> Path:
        return self.data_dir / "gallery" / "snapshots"

    @property
    def gallery_recordings_dir(self) -> Path:
        return self.data_dir / "gallery" / "recordings"

    @property
    def events_snapshots_dir(self) -> Path:
        return self.data_dir / "events" / "snapshots"

    @property
    def events_recordings_dir(self) -> Path:
        return self.data_dir / "events" / "recordings"

    @property
    def album_dir(self) -> Path:
        return self.data_dir / "album"


settings = Settings()
