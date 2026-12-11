"""Aggregates for the dashboards and the statistics page."""
from __future__ import annotations

from .. import db
from ..constants import STATUS_ORDER


def overview() -> dict:
    row = db.query_one(
        "SELECT COUNT(*) AS total, "
        "SUM(status NOT IN ('DRAFT', 'ACCEPTED', 'REJECTED')) AS in_progress, "
        "SUM(status='DRAFT') AS drafts, SUM(status='ACCEPTED') AS accepted, "
        "SUM(status='REJECTED') AS rejected, SUM(status='INCOMPLETE') AS incomplete, "
        "SUM(status IN ('EVALUATED', 'INTERVIEWED')) AS awaiting_decision FROM applications "
        "WHERE protocol_no IS NOT NULL")
    return {key: (row[key] or 0) for key in row.keys()}


def by_status() -> list[tuple[str, int]]:
    counts = {row["status"]: row["c"] for row in db.query(
        "SELECT status, COUNT(*) AS c FROM applications WHERE protocol_no IS NOT NULL GROUP BY status")}
    return [(status, counts[status]) for status in STATUS_ORDER if counts.get(status)]


def by_program() -> list[dict]:
    rows = db.query(
        "SELECT p.id, p.name, p.max_positions, p.deadline, p.is_active, "
        "COUNT(a.id) AS total, "
        "COUNT(a.id) AS submitted, "
        "SUM(a.status='ACCEPTED') AS accepted, SUM(a.status='REJECTED') AS rejected, "
        "SUM(a.status='INCOMPLETE') AS incomplete, "
        "AVG(CASE WHEN a.status<>'DRAFT' THEN a.gpa END) AS avg_gpa "
        "FROM programs p LEFT JOIN applications a ON a.program_id = p.id AND a.protocol_no IS NOT NULL "
        "GROUP BY p.id ORDER BY p.name")
    return [{key: (row[key] if key in ("name", "deadline", "avg_gpa") else (row[key] or 0))
             for key in row.keys()} for row in rows]


def monthly_submissions() -> list[tuple[str, int]]:
    return [(row["month"], row["c"]) for row in db.query(
        "SELECT substr(submitted_at, 1, 7) AS month, COUNT(*) AS c FROM applications "
        "WHERE submitted_at IS NOT NULL GROUP BY month ORDER BY month")]


def document_checks() -> dict:
    """Outcome of the automatic content checks, per verdict and per engine."""
    verdicts = {row["ai_status"]: row["c"] for row in db.query(
        "SELECT ai_status, COUNT(*) AS c FROM documents GROUP BY ai_status")}
    engines = {row["ai_engine"]: row["c"] for row in db.query(
        "SELECT ai_engine, COUNT(*) AS c FROM documents WHERE ai_engine IS NOT NULL GROUP BY ai_engine")}
    calls = db.query_one(
        "SELECT COUNT(*) AS total, SUM(outcome='ok') AS ok, SUM(chars_sent) AS chars, "
        "SUM(redactions) AS redactions, AVG(duration_ms) AS avg_ms FROM ai_calls")
    return {"verdicts": verdicts, "engines": engines,
            "calls": {key: (calls[key] or 0) for key in calls.keys()}}
