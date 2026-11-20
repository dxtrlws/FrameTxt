"""Paths and runtime settings, read from environment variables.

Inside Docker the defaults match the volumes in docker-compose.yml:
  /config  database, secret key, logs
  /assets  stills, renders, backed-up original thumbnails
  /media   your TV folders, mounted read-only (used for frame grabs later)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    config_dir: Path
    assets_dir: Path
    media_dir: Path
    static_dir: Path
    port: int
    plex_timeout: float

    @property
    def db_path(self) -> Path:
        return self.config_dir / "frametxt.db"

    @property
    def secret_key_path(self) -> Path:
        return self.config_dir / "secret.key"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path}"


@lru_cache
def get_settings() -> Settings:
    here = Path(__file__).resolve().parent
    settings = Settings(
        config_dir=Path(os.environ.get("FRAMETXT_CONFIG", "/config")),
        assets_dir=Path(os.environ.get("FRAMETXT_ASSETS", "/assets")),
        media_dir=Path(os.environ.get("FRAMETXT_MEDIA", "/media")),
        static_dir=Path(os.environ.get("FRAMETXT_STATIC", str(here.parent / "static"))),
        port=int(os.environ.get("FRAMETXT_PORT", "8789")),
        plex_timeout=float(os.environ.get("FRAMETXT_PLEX_TIMEOUT", "15")),
    )
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    settings.assets_dir.mkdir(parents=True, exist_ok=True)
    return settings
