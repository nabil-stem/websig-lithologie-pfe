"""Application settings, read from environment variables or a `.env` file.

No absolute machine paths in code: everything goes through `Settings`.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_prefix="WEBSIG_", extra="ignore"
    )

    app_name: str = "WebSIG Lithologie — Khouribga"
    version: str = "0.1.0"
    data_dir: Path = REPO_ROOT / "data"
    redis_url: str = "redis://localhost:6379/0"
    # Overrides for tests / Windows dev without Redis: "memory://" and "cache+memory://".
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    celery_always_eager: bool = False
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    # Optional location of full Sentinel-2 SAFE tiles kept outside the repo (Windows path limit).
    s2_safe_dir: Path | None = None

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def interim_dir(self) -> Path:
        return self.data_dir / "interim"


@lru_cache
def get_settings() -> Settings:
    return Settings()
