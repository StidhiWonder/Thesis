"""In-app notifications."""
from __future__ import annotations

from .. import db


def notify(user_id: int, title: str, message: str = "", link: str = "") -> None:
    db.execute("INSERT INTO notifications (user_id, title, message, link, created_at) VALUES (?,?,?,?,?)",
               [user_id, title, message, link, db.utcnow()])


def notify_role(role: str, title: str, message: str = "", link: str = "") -> None:
    """Notify every active user that has ``role``."""
    for user in db.query("SELECT id FROM users WHERE role=? AND is_active=1", [role]):
        notify(user["id"], title, message, link)


def unread_count(user_id: int) -> int:
    return db.scalar("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", [user_id]) or 0


def mark_all_read(user_id: int) -> None:
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0", [user_id])
