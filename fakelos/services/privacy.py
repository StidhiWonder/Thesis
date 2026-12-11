"""GDPR support: access (art. 15), rectification (art. 16), erasure
(art. 17), withdrawal of consent (art. 7) and storage limitation (art. 5)."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from flask import url_for
from werkzeug.security import generate_password_hash

from .. import db
from . import audit, documents, notifications

# Personal fields of an application that are blanked on erasure. Programme,
# state and grade stay, because without the identity they are statistics.
_ERASED_FIELDS = ("phone", "date_of_birth", "gender", "address", "nationality", "id_number",
                  "institution", "degree_title", "graduation_year", "english_level",
                  "english_cert", "work_experience", "ai_check_result", "decision_note")


class PrivacyError(ValueError):
    pass


def export_user_data(user) -> dict:
    """Everything stored about ``user``, as a JSON-serialisable structure."""
    export = {
        "exported_at": db.utcnow(),
        "account": {key: user[key] for key in
                    ("id", "email", "first_name", "last_name", "role", "created_at",
                     "gdpr_consent", "gdpr_consent_date")},
        "applications": [],
        "privacy_requests": [dict(row) for row in db.query(
            "SELECT kind, details, status, reason, created_at, decided_at FROM privacy_requests "
            "WHERE user_id=? ORDER BY id", [user["id"]])],
        "activity_log": [dict(row) for row in db.query(
            "SELECT action, details, ip_address, created_at FROM audit_log WHERE user_id=? ORDER BY id",
            [user["id"]])],
        "notifications": [dict(row) for row in db.query(
            "SELECT title, message, created_at FROM notifications WHERE user_id=? ORDER BY id",
            [user["id"]])],
    }
    for application in db.query("SELECT * FROM applications WHERE applicant_id=? ORDER BY id", [user["id"]]):
        record = {key: application[key] for key in application.keys() if key != "ai_check_result"}
        record["documents"] = [dict(row) for row in db.query(
            "SELECT doc_type, original_filename, file_size, sha256, ai_status, ai_comment, ai_engine, "
            "uploaded_at FROM documents WHERE application_id=? ORDER BY id", [application["id"]])]
        record["status_history"] = [dict(row) for row in db.query(
            "SELECT old_status, new_status, comment, created_at FROM status_history "
            "WHERE application_id=? ORDER BY id", [application["id"]])]
        record["evaluation_scores"] = [dict(row) for row in db.query(
            "SELECT average_score, submitted_at FROM evaluations WHERE application_id=? AND is_submitted=1",
            [application["id"]])]
        record["interview"] = [dict(row) for row in db.query(
            "SELECT scheduled_date, scheduled_time, location, status, notes FROM interviews "
            "WHERE application_id=?", [application["id"]])]
        record["transfers_to_ai_provider"] = [dict(row) for row in db.query(
            "SELECT provider, model, endpoint_host, chars_sent, redactions, created_at FROM ai_calls "
            "WHERE application_id=? ORDER BY id", [application["id"]])]
        export["applications"].append(record)
    return export


def create_request(user, kind: str, details: str) -> int:
    if kind not in ("correction", "deletion"):
        raise PrivacyError("Άγνωστο είδος αιτήματος.")
    if kind == "correction" and not details.strip():
        raise PrivacyError("Περιγράψτε ποιο στοιχείο πρέπει να διορθωθεί.")
    if db.query_one("SELECT id FROM privacy_requests WHERE user_id=? AND kind=? AND status='pending'",
                    [user["id"], kind]):
        raise PrivacyError("Έχετε ήδη ένα ανοιχτό αίτημα αυτού του είδους.")
    request_id = db.execute(
        "INSERT INTO privacy_requests (user_id, kind, details, created_at) VALUES (?,?,?,?)",
        [user["id"], kind, details.strip(), db.utcnow()]).lastrowid
    audit.record(f"{kind}_requested", user["id"], details.strip()[:200])
    notifications.notify_role("admin", "Νέο αίτημα προσωπικών δεδομένων",
                              f"{user['first_name']} {user['last_name']}",
                              url_for("admin.privacy"))
    return request_id


def decide_request(privacy_request, approve: bool, reason: str, admin) -> None:
    if privacy_request["status"] != "pending":
        raise PrivacyError("Το αίτημα έχει ήδη διεκπεραιωθεί.")
    if not approve and not reason.strip():
        raise PrivacyError("Γράψτε τον λόγο της απόρριψης· ο αιτών έχει δικαίωμα να τον γνωρίζει.")
    db.execute("UPDATE privacy_requests SET status=?, decided_by=?, decided_at=?, reason=? WHERE id=?",
               ["approved" if approve else "rejected", admin["id"], db.utcnow(), reason.strip(),
                privacy_request["id"]])
    subject = privacy_request["user_id"]
    if not approve:
        audit.record("request_rejected", subject, f"Αίτημα #{privacy_request['id']}: {reason.strip()}")
        notifications.notify(subject, "Το αίτημά σας απορρίφθηκε", reason.strip(),
                             url_for("applicant.privacy"))
        return
    audit.record("request_approved", subject, f"Αίτημα #{privacy_request['id']}.")
    if privacy_request["kind"] == "deletion":
        erase_user(subject, f"Αίτημα διαγραφής #{privacy_request['id']}.")
    else:
        notifications.notify(subject, "Το αίτημα διόρθωσης εγκρίθηκε",
                             "Η γραμματεία διόρθωσε τα στοιχεία σας.", url_for("applicant.privacy"))


def erase_application(application_id: int) -> None:
    """Remove the personal content of one application, keeping its statistics."""
    documents.delete_all(application_id)
    assignments = ", ".join(f"{name}=NULL" for name in _ERASED_FIELDS)
    db.execute(f"UPDATE applications SET {assignments} WHERE id=?", [application_id])
    db.execute("UPDATE evaluations SET comments=NULL WHERE application_id=?", [application_id])
    db.execute("UPDATE interviews SET notes=NULL, evaluator_notes=NULL WHERE application_id=?",
               [application_id])


def erase_user(user_id: int, reason: str) -> None:
    """Erase a data subject: files and personal fields go, the account is
    anonymised and disabled. Open applications are closed as rejected."""
    for application in db.query("SELECT id, status FROM applications WHERE applicant_id=?", [user_id]):
        erase_application(application["id"])
        if application["status"] not in ("ACCEPTED", "REJECTED", "DRAFT"):
            db.execute("UPDATE applications SET status='REJECTED', updated_at=? WHERE id=?",
                       [db.utcnow(), application["id"]])
            db.execute("INSERT INTO status_history (application_id, old_status, new_status, comment, "
                       "created_at) VALUES (?,?,'REJECTED',?,?)",
                       [application["id"], application["status"],
                        "Κλείσιμο λόγω διαγραφής δεδομένων κατόπιν αιτήματος.", db.utcnow()])
    db.execute("DELETE FROM notifications WHERE user_id=?", [user_id])
    db.execute("DELETE FROM login_attempts WHERE email=(SELECT email FROM users WHERE id=?)", [user_id])
    db.execute(
        "UPDATE users SET first_name='—', last_name='—', email=?, password_hash=?, is_active=0, "
        "gdpr_consent=0 WHERE id=?",
        [f"erased-{user_id}@invalid", generate_password_hash(secrets.token_hex(24)), user_id])
    db.execute("UPDATE audit_log SET ip_address=NULL WHERE user_id=?", [user_id])
    audit.record("data_erased", user_id, reason)


def revoke_consent(user) -> None:
    """Withdrawal of consent: recorded, and the secretariat is told so that
    it decides what happens to applications already under way."""
    db.execute("UPDATE users SET gdpr_consent=0 WHERE id=?", [user["id"]])
    audit.record("consent_revoked", user["id"], "Ανάκληση συγκατάθεσης από τον χρήστη.")
    notifications.notify_role("admin", "Ανάκληση συγκατάθεσης",
                              f"{user['first_name']} {user['last_name']} ({user['email']})",
                              url_for("admin.privacy"))


def purge_expired(months: int) -> int:
    """Storage limitation: erase closed applications older than ``months``
    unless the applicant agreed to longer retention. Returns how many."""
    limit = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30 * months))
    rows = db.query(
        "SELECT id, applicant_id FROM applications WHERE status IN ('ACCEPTED', 'REJECTED') "
        "AND data_retention_consent=0 AND updated_at < ? AND institution IS NOT NULL",
        [limit.isoformat(timespec="seconds")])
    for row in rows:
        erase_application(row["id"])
        audit.record("retention_purge", row["applicant_id"],
                     f"Αίτηση #{row['id']}: λήξη περιόδου διατήρησης {months} μηνών.")
    return len(rows)
