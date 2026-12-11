"""Configuration, read from environment variables (see ``.env.example``).

Nothing secret lives in the source tree: the session key is taken from
``SECRET_KEY`` or generated once and stored in the instance folder, and
the language-model credentials only ever come from the environment.
"""
from __future__ import annotations

import os
import secrets
from datetime import timedelta


def _flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    # --- storage ------------------------------------------------------
    DATABASE = None            # resolved in init_app (instance folder)
    UPLOAD_FOLDER = None       # resolved in init_app (instance folder)
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024          # 10 MB per request
    ALLOWED_EXTENSIONS = {"pdf", "docx", "jpg", "jpeg", "png"}

    # --- sessions -----------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SESSION_COOKIE_NAME = "fakelos_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _flag("SESSION_COOKIE_SECURE")
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # --- login throttling ---------------------------------------------
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCK_MINUTES = int(os.environ.get("LOGIN_LOCK_MINUTES", "15"))

    # --- language model -----------------------------------------------
    # AI_PROVIDER: "openai" (any OpenAI-compatible endpoint), "anthropic"
    # or "none". Without an API key the rule-based engine is used and no
    # document text leaves the server.
    AI_PROVIDER = os.environ.get("AI_PROVIDER", "openai").strip().lower()
    AI_API_KEY = os.environ.get("AI_API_KEY", "").strip()
    AI_MODEL = os.environ.get("AI_MODEL", "gpt-4o-mini").strip()
    AI_API_URL = os.environ.get("AI_API_URL", "").strip()
    AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "45"))
    AI_MAX_CHARS = int(os.environ.get("AI_MAX_CHARS", "6000"))
    AI_REDACT_PII = _flag("AI_REDACT_PII", True)

    # --- misc ---------------------------------------------------------
    DEMO_MODE = _flag("DEMO_MODE")
    RETENTION_MONTHS = int(os.environ.get("RETENTION_MONTHS", "12"))
    PAGE_SIZE = 20

    @staticmethod
    def init_app(app) -> None:
        """Resolve paths that depend on the instance folder."""
        app.config["DATABASE"] = os.environ.get("DATABASE") or os.path.join(
            app.instance_path, "fakelos.db")
        app.config["UPLOAD_FOLDER"] = os.environ.get("UPLOAD_FOLDER") or os.path.join(
            app.instance_path, "uploads")
        if not app.config.get("SECRET_KEY"):
            app.config["SECRET_KEY"] = _persistent_secret(app.instance_path)


def _persistent_secret(instance_path: str) -> str:
    """Return a session key that survives restarts.

    A random key generated at import time would log every user out on each
    restart, so the key is created once and kept in the instance folder
    (which is never committed).
    """
    path = os.path.join(instance_path, "secret_key")
    try:
        with open(path, encoding="ascii") as handle:
            key = handle.read().strip()
            if key:
                return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(key)
    except OSError:
        pass
    return key
