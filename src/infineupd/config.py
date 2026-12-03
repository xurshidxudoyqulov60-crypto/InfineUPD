"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for the InfineUPD bot."""

    bot_token: str
    gemini_api_key: str
    gemini_model: str
    upg_refresh_minutes: int
    usd_rate_fallback: float
    db_path: Path


def load_settings() -> Settings:
    """Load configuration from `.env` and environment variables."""
    load_dotenv()
    return Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        upg_refresh_minutes=max(5, int(os.getenv("UPG_REFRESH_MINUTES", "30"))),
        usd_rate_fallback=float(os.getenv("USD_RATE_FALLBACK", "12100")),
        db_path=Path(os.getenv("DB_PATH", "data/infineupd.db")),
    )
