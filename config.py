"""Application configuration for AWS Student Builder Group - GEC Ambikapur."""

import os
import secrets
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "app_data"))


def _load_secret_key() -> str:
    """Use SECRET_KEY env var when set; otherwise persist a generated key in DATA_DIR."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / ".secret_key"
    if key_file.is_file():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    return generated


class Config:
    """Base configuration shared across environments."""

    SECRET_KEY = _load_secret_key()
    DATA_DIR = DATA_DIR

    # Supabase PostgreSQL (takes precedence whenever DATABASE_URL is set to postgres:// or postgresql://)
    DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://") :]

    # Supabase Storage (server-side only — never expose SERVICE_ROLE_KEY to templates/frontend)
    SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    SUPABASE_SERVICE_ROLE_KEY = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    SUPABASE_STORAGE_BUCKET = (os.environ.get("SUPABASE_STORAGE_BUCKET") or "sbg-media").strip()

    # Local SQLite fallback (used only when DATABASE_URL is not configured)
    DATABASE_PATH = Path(os.environ.get("DATABASE_PATH", DATA_DIR / "sbg.db"))
    STATIC_DIR = BASE_DIR / "static"
    UPLOAD_ROOT = Path(os.environ.get("UPLOAD_ROOT", STATIC_DIR / "uploads"))
    UPLOAD_SUBDIRS = ("campus", "events", "media", "team", "resources", "certificates", "announcements", "templates", "branding")
    BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", DATA_DIR / "backups"))
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB upload ceiling
    ALLOWED_IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "webp", "gif"})
    ALLOWED_TEMPLATE_EXTENSIONS = frozenset({"png", "jpg", "jpeg"})
    GENERATED_CERT_DIR = Path(os.environ.get("GENERATED_CERT_DIR", STATIC_DIR / "generated_certificates"))
    CERT_TEMP_DIR = Path(os.environ.get("CERT_TEMP_DIR", DATA_DIR / "tmp_zips"))

    # Session & CSRF hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    CSRF_ENABLED = True

    # Failed login rate limiting
    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCKOUT_MINUTES = 15

    # Pagination defaults
    EVENTS_PER_PAGE = 9
    ANNOUNCEMENTS_PER_PAGE = 10
    MEDIA_PER_PAGE = 12
    LEADERBOARD_HOME_LIMIT = 5
