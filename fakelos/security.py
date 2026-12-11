"""Authentication, authorisation and request hardening.

* session-based login with role checks (:func:`login_required`,
  :func:`role_required`);
* CSRF protection for every state-changing request;
* throttling of repeated failed logins;
* security headers on every response.
"""
from __future__ import annotations

import hmac
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlsplit

from flask import (abort, current_app, flash, g, redirect, request, session,
                   url_for)

from . import db

CSRF_SESSION_KEY = "_csrf"
CSRF_FIELD = "csrf_token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


# --- current user -------------------------------------------------------
def load_user() -> None:
    """Attach the logged-in user to ``g`` (or ``None``).

    The session also stores a fingerprint of the password hash; changing
    the password therefore ends every other open session of the account.
    """
    g.user = None
    user_id = session.get("user_id")
    if not user_id:
        return
    user = db.query_one("SELECT * FROM users WHERE id=?", [user_id])
    if (user is None or not user["is_active"]
            or session.get("pw") != password_fingerprint(user["password_hash"])):
        session.clear()
        return
    g.user = user


def password_fingerprint(password_hash: str) -> str:
    return password_hash[-16:]


def log_in(user) -> None:
    """Start a fresh session for ``user`` (prevents session fixation)."""
    session.clear()
    session["user_id"] = user["id"]
    session["pw"] = password_fingerprint(user["password_hash"])
    session.permanent = True


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Συνδεθείτε για να συνεχίσετε.", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles: str):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def home_endpoint(role: str) -> str:
    return {"applicant": "applicant.dashboard", "evaluator": "evaluator.dashboard",
            "admin": "admin.dashboard"}.get(role, "auth.login")


def safe_next(target: str | None) -> str | None:
    """Accept only same-site relative redirect targets (no open redirect)."""
    if not target:
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


# --- CSRF ---------------------------------------------------------------
def csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def _check_csrf() -> None:
    if request.method in SAFE_METHODS or not current_app.config.get("CSRF_ENABLED", True):
        return
    sent = request.form.get(CSRF_FIELD) or request.headers.get("X-CSRF-Token", "")
    expected = session.get(CSRF_SESSION_KEY, "")
    if not expected or not hmac.compare_digest(str(sent), str(expected)):
        abort(400, description="Η φόρμα έληξε ή δεν είναι έγκυρη. Ανανεώστε τη σελίδα και δοκιμάστε ξανά.")


# --- login throttling ---------------------------------------------------
def login_locked(email: str) -> bool:
    """True when too many recent failures were recorded for ``email``."""
    window = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        minutes=current_app.config["LOGIN_LOCK_MINUTES"])
    last_success = db.scalar(
        "SELECT MAX(created_at) FROM login_attempts WHERE email=? AND succeeded=1", [email]) or ""
    since = max(window.isoformat(timespec="seconds"), last_success)
    failures = db.scalar(
        "SELECT COUNT(*) FROM login_attempts WHERE email=? AND succeeded=0 AND created_at>?",
        [email, since])
    return failures >= current_app.config["LOGIN_MAX_ATTEMPTS"]


def record_login(email: str, succeeded: bool) -> None:
    db.execute("INSERT INTO login_attempts (email, ip_address, succeeded, created_at) VALUES (?,?,?,?)",
               [email, request.remote_addr, 1 if succeeded else 0, db.utcnow()])
    # The failed attempt must be kept even though the request ends in an error page
    db.commit()


# --- response headers ---------------------------------------------------
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; "
       "form-action 'self'; frame-ancestors 'none'")


def _set_headers(response):
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if g.get("user") is not None and request.endpoint != "static":
        # Pages with personal data must not be kept by shared browsers or proxies
        response.headers["Cache-Control"] = "no-store"
    return response


def init_app(app) -> None:
    app.before_request(load_user)
    app.before_request(_check_csrf)
    app.after_request(_set_headers)
    app.jinja_env.globals["csrf_token"] = csrf_token
