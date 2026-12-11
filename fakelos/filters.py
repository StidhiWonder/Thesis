"""Template helpers: date formatting, labels and the values every page needs."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app, g

from . import constants
from .services import llm, notifications

try:
    LOCAL_ZONE = ZoneInfo("Europe/Athens")
except ZoneInfoNotFoundError:            # Windows without the ``tzdata`` package
    LOCAL_ZONE = timezone(timedelta(hours=2), "EET")
MONTHS = ["Ιανουαρίου", "Φεβρουαρίου", "Μαρτίου", "Απριλίου", "Μαΐου", "Ιουνίου", "Ιουλίου",
          "Αυγούστου", "Σεπτεμβρίου", "Οκτωβρίου", "Νοεμβρίου", "Δεκεμβρίου"]
WEEKDAYS = ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"]


def _parse(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace(" ", "T"))
    except ValueError:
        return None


def format_datetime(value, with_time: bool = True) -> str:
    """Stored UTC timestamp -> local Greek time, ``12/10/2026 14:05``."""
    parsed = _parse(value)
    if parsed is None:
        return "—"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    local = parsed.astimezone(LOCAL_ZONE)
    return local.strftime("%d/%m/%Y %H:%M" if with_time else "%d/%m/%Y")


def format_date(value) -> str:
    """Calendar date (no time zone involved), ``12/10/2026``."""
    if not value:
        return "—"
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def format_long_date(value) -> str:
    """``Τρίτη 13 Οκτωβρίου 2026``."""
    try:
        day = date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return "—"
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]} {day.year}"


def format_filesize(size) -> str:
    if not size:
        return "—"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def format_number(value, digits: int = 2) -> str:
    """Decimal with a comma, as written in Greek (``8,5``)."""
    if value is None or value == "":
        return "—"
    try:
        return f"{float(value):.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")
    except (TypeError, ValueError):
        return str(value)


def from_json(value):
    try:
        return json.loads(value) if value else None
    except (json.JSONDecodeError, TypeError):
        return None


def days_until(value) -> int | None:
    try:
        return (date.fromisoformat(str(value)[:10]) - date.today()).days
    except (ValueError, TypeError):
        return None


EXTRACTED_LABELS = {
    "institution": "Ίδρυμα / φορέας", "institution_category": "Είδος φορέα",
    "degree_title": "Τίτλος", "gpa": "Βαθμός", "graduation_year": "Έτος",
    "holder_name": "Κάτοχος / υπογράφων",
}


def init_app(app) -> None:
    env = app.jinja_env
    env.filters.update(dt=format_datetime, d=format_date, longdate=format_long_date,
                       filesize=format_filesize, num=format_number, from_json=from_json,
                       days_until=days_until)
    env.globals.update(
        STATUS_LABELS=constants.STATUS_LABELS, DOC_STATUS_LABELS=constants.DOC_STATUS_LABELS,
        ROLE_LABELS=constants.ROLE_LABELS, ALL_FIELDS=constants.ALL_FIELDS,
        INTERVIEW_STATUS_LABELS=constants.INTERVIEW_STATUS_LABELS,
        PRIVACY_KIND_LABELS=constants.PRIVACY_KIND_LABELS,
        PRIVACY_STATUS_LABELS=constants.PRIVACY_STATUS_LABELS,
        AUDIT_LABELS=constants.AUDIT_LABELS, EXTRACTED_LABELS=EXTRACTED_LABELS,
        TRACK=constants.TRACK, STATUS_ORDER=constants.STATUS_ORDER)

    @app.context_processor
    def inject_common() -> dict:
        from . import __version__
        user = g.get("user")
        return {
            "current_user": user,
            "unread_notifications": notifications.unread_count(user["id"]) if user else 0,
            "ai_engine": llm.describe(),
            "app_version": __version__,
            "demo_mode": current_app.config["DEMO_MODE"],
            "today": date.today().isoformat(),
        }
