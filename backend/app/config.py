from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "loadlens.db"


@dataclass(frozen=True)
class Settings:
    """Application configuration loaded from environment or defaults."""

    app_name: str
    base_dir: Path
    db_path: Path
    database_url: str
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)


def get_settings() -> Settings:
    """Return application settings with optional environment overrides."""
    raw_db_url = os.getenv("LOADLENS_DATABASE_URL")
    db_path = Path(os.getenv("LOADLENS_DB_PATH", str(DEFAULT_DB_PATH)))
    database_url = raw_db_url or f"sqlite:///{db_path.as_posix()}"
    return Settings(
        app_name="Load Lens API",
        base_dir=BASE_DIR,
        db_path=db_path,
        database_url=database_url,
    )
