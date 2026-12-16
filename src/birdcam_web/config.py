from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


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
