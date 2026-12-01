"""Application configuration for Resonance — Feel Every Frequency (Liquid Crystal Edition)."""
import os
import shutil
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# Automatically load .env if present (without requiring external dependencies)
env_file = BASE_DIR / ".env"
if not env_file.exists() and (BASE_DIR.parent / ".env").exists():
    env_file = BASE_DIR.parent / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip("'\"")
        if k not in os.environ:
            os.environ[k] = v

IS_VERCEL = bool(os.environ.get("VERCEL"))


class Config:
    """Centralized configuration for Flask, Database, and Storage."""

    APP_NAME = "Resonance"
    TAGLINE = "Feel Every Frequency."
    SECRET_KEY = os.environ.get("RESONANCE_SECRET_KEY", "resonance-liquid-crystal-key-2026")

    # Session cookie security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = 86400 * 30  # 30 days

    # Base repository directories
    BASE_DIR = BASE_DIR
    STATIC_DIR = BASE_DIR / "static"
    TEMPLATES_DIR = BASE_DIR / "templates"
    SCHEMA_PATH = BASE_DIR / "database" / "schema.sql"
    POSTGRES_SCHEMA_PATH = BASE_DIR / "database" / "postgres_schema.sql"

    IS_VERCEL = IS_VERCEL

    # Supabase Configuration (supports both legacy JWT keys and modern sb_secret_ / sb_publishable_ keys)
    SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    SUPABASE_SERVICE_ROLE_KEY = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or os.environ.get("SUPABASE_SECRET_KEY")
        or os.environ.get("SUPABASE_SERVICE_KEY")
        or ""
    ).strip()
    SUPABASE_ANON_KEY = (
        os.environ.get("SUPABASE_ANON_KEY")
        or os.environ.get("SUPABASE_PUBLISHABLE_KEY")
        or ""
    ).strip()
    SUPABASE_STORAGE_BUCKET = os.environ.get("SUPABASE_STORAGE_BUCKET", "resonance-audio").strip()

    # Database Configuration (PostgreSQL when DATABASE_URL is set, otherwise SQLite fallback)
    DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
    USE_POSTGRES = bool(DATABASE_URL)
    USE_SUPABASE_STORAGE = bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)

    if IS_VERCEL:
        # Vercel serverless has a read-only filesystem; writable local temp lives in /tmp
        RUNTIME_DIR = Path(tempfile.gettempdir()) / "resonance"
        DATABASE_DIR = RUNTIME_DIR / "database"
        DATABASE_PATH = DATABASE_DIR / "resonance.db"
        UPLOADS_DIR = RUNTIME_DIR / "uploads"
        COVERS_DIR = RUNTIME_DIR / "covers"
    else:
        RUNTIME_DIR = BASE_DIR
        DATABASE_DIR = BASE_DIR / "database"
        DATABASE_PATH = DATABASE_DIR / "resonance.db"
        UPLOADS_DIR = BASE_DIR / "uploads"
        COVERS_DIR = BASE_DIR / "covers"

    # Upload limits & allowed audio formats (50 MB max per request)
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB", "50")) * 1024 * 1024
    ALLOWED_AUDIO_EXTENSIONS = {"mp3", "flac", "wav", "ogg", "m4a", "aac", "opus"}

    # Server network binding
    HOST = os.environ.get("HOST", "0.0.0.0")
    PORT = int(os.environ.get("PORT", "5000"))
    DEBUG = os.environ.get("FLASK_DEBUG", "0") == "1"

    @classmethod
    def ensure_directories(cls) -> None:
        """Create required runtime directories if they do not exist."""
        for folder in (cls.DATABASE_DIR, cls.UPLOADS_DIR, cls.COVERS_DIR):
            folder.mkdir(parents=True, exist_ok=True)

        if cls.IS_VERCEL and not cls.USE_POSTGRES:
            # Seed /tmp database from repository database if using SQLite fallback on Vercel
            bundled_db = cls.BASE_DIR / "database" / "resonance.db"
            if bundled_db.exists() and not cls.DATABASE_PATH.exists():
                shutil.copy2(bundled_db, cls.DATABASE_PATH)

            # Copy bundled uploads to /tmp so they can be read and written
            bundled_uploads = cls.BASE_DIR / "uploads"
            if bundled_uploads.exists():
                for item in bundled_uploads.glob("*"):
                    dest = cls.UPLOADS_DIR / item.name
                    if not dest.exists() and item.is_file():
                        shutil.copy2(item, dest)

            # Copy bundled covers to /tmp
            bundled_covers = cls.BASE_DIR / "covers"
            if bundled_covers.exists():
                for item in bundled_covers.glob("*"):
                    dest = cls.COVERS_DIR / item.name
                    if not dest.exists() and item.is_file():
                        shutil.copy2(item, dest)
