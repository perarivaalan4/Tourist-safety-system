import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    MONGODB_URI = os.environ.get("MONGODB_URI")
    MONGODB_DB = os.environ.get("MONGODB_DB", "tourist_safety")
    MONGODB_SERVER_SELECTION_TIMEOUT_MS = int(
        os.environ.get("MONGODB_SERVER_SELECTION_TIMEOUT_MS", "10000")
    )
    MONGODB_CONNECT_TIMEOUT_MS = int(
        os.environ.get("MONGODB_CONNECT_TIMEOUT_MS", "10000")
    )
    MONGODB_SOCKET_TIMEOUT_MS = int(
        os.environ.get("MONGODB_SOCKET_TIMEOUT_MS", "20000")
    )
    MONGODB_WAIT_QUEUE_TIMEOUT_MS = int(
        os.environ.get("MONGODB_WAIT_QUEUE_TIMEOUT_MS", "10000")
    )
    MONGODB_MAX_POOL_SIZE = int(os.environ.get("MONGODB_MAX_POOL_SIZE", "50"))
    UPLOAD_FOLDER = str(PROJECT_DIR / "uploads")
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    GOOGLE_PLACES_API_KEY = os.environ.get(
        "GOOGLE_PLACES_API_KEY", os.environ.get("GOOGLE_MAPS_API_KEY", "")
    )
    GOOGLE_PLACES_API_KEY_FALLBACK = os.environ.get(
        "GOOGLE_PLACES_API_KEY_FALLBACK", ""
    )
    APP_VERSION = os.environ.get("APP_VERSION", "Unreleased")
    SAFORA_TEAM_NAME = os.environ.get("SAFORA_TEAM_NAME", "")
    SAFORA_SUPPORT_EMAIL = os.environ.get("SAFORA_SUPPORT_EMAIL", "")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    _is_production = os.environ.get(
        "APP_ENV", os.environ.get("FLASK_ENV", "development")
    ).lower() == "production"
    SESSION_COOKIE_SECURE = _is_production or os.environ.get("COOKIE_SECURE", "0") == "1"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    WTF_CSRF_TIME_LIMIT = 3600
