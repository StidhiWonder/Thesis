"""Accountability log for privacy-relevant events (GDPR art. 5(2))."""
from __future__ import annotations

from flask import g, has_request_context, request

from .. import db


def record(action: str, user_id: int | None, details: str = "", actor_id: int | None = None) -> None:
    """Store who did what to whose data.

    ``user_id`` is the data subject; ``actor_id`` defaults to the logged-in
    user (or stays empty for automatic jobs).
    """
    ip = None
    if has_request_context():
        ip = request.remote_addr
        if actor_id is None and g.get("user") is not None:
            actor_id = g.user["id"]
    db.execute("INSERT INTO audit_log (user_id, actor_id, action, details, ip_address, created_at) "
               "VALUES (?,?,?,?,?,?)", [user_id, actor_id, action, details, ip, db.utcnow()])
