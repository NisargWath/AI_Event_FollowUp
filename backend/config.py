"""Central configuration. All environment access happens here."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_path(value: str) -> str:
    """Make relative paths relative to the repository root."""
    path = Path(value)
    return str(path if path.is_absolute() else BASE_DIR / path)


def _optional_float(name: str):
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else None


class Config:
    APP_NAME = "AI Post-Event Follow-Up Assistant"
    APP_VERSION = "0.1.0"

    ENVIRONMENT = os.getenv("FLASK_ENV", "development")
    DEBUG = ENVIRONMENT == "development"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
    AUTO_PROCESS_NOTES = True
    # Gemini
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "60"))
    GEMINI_MAX_ATTEMPTS = int(os.getenv("GEMINI_MAX_ATTEMPTS", "3"))
    # Free tiers allow only a few requests per minute. Set GEMINI_MIN_INTERVAL_SECONDS
    # (for example 4.5 for a 15-per-minute limit) so batches stay under it.
    GEMINI_MIN_INTERVAL_SECONDS = float(os.getenv("GEMINI_MIN_INTERVAL_SECONDS", "0"))
    GEMINI_MAX_RETRY_WAIT_SECONDS = float(os.getenv("GEMINI_MAX_RETRY_WAIT_SECONDS", "70"))
    # Free tiers allow only a few requests per minute. Set GEMINI_MIN_INTERVAL_SECONDS
    # (for example 4.5 for a 15-per-minute limit) so batches stay under it.
    GEMINI_MIN_INTERVAL_SECONDS = float(os.getenv("GEMINI_MIN_INTERVAL_SECONDS", "0"))
    GEMINI_MAX_RETRY_WAIT_SECONDS = float(os.getenv("GEMINI_MAX_RETRY_WAIT_SECONDS", "70"))
    # Unset by default: leave the model at its recommended default temperature.
    GEMINI_TEMPERATURE = _optional_float("GEMINI_TEMPERATURE")

    # Storage
    DATABASE_PATH = _resolve_path(os.getenv("DATABASE_PATH", "data/followup.db"))
    UPLOAD_FOLDER = _resolve_path(os.getenv("UPLOAD_FOLDER", "uploads"))
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "10")) * 1024 * 1024