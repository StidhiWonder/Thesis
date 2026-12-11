"""Application life-cycle.

Every change of state goes through :func:`change_status`, which refuses
transitions the state machine does not allow, writes the history entry
and informs the people concerned.
"""
from __future__ import annotations

from flask import url_for

from .. import db
from ..constants import STATUS_LABELS, TRANSITIONS
from . import audit, documents, notifications, programs


class WorkflowError(ValueError):
    """The requested action is not allowed in the current state."""


# What the applicant is told when the application reaches a state
_APPLICANT_MESSAGES = {
    "COMPLETE": "Ο έλεγχος πληρότητας ολοκληρώθηκε χωρίς προβλήματα. Η αίτηση προωθείται για αξιολόγηση.",
    "INCOMPLETE": "Ο έλεγχος πληρότητας εντόπισε προβλήματα. Δείτε τα και διορθώστε την αίτηση.",
    "INTERVIEW_REQUIRED": "Έχετε κληθεί σε συνέντευξη. Επιλέξτε ημέρα και ώρα.",
    "INTERVIEW_SCHEDULED": "Η συνέντευξή σας κλείστηκε.",
    "INTERVIEWED": "Η συνέντευξή σας καταχωρίστηκε ως ολοκληρωμένη.",
    "ACCEPTED": "Η αίτησή σας έγινε δεκτή. Συγχαρητήρια!",
    "REJECTED": "Η αίτησή σας δεν έγινε δεκτή.",
}


def get(application_id: int):
    """Application with programme and applicant details, or ``None``."""
    return db.query_one(
        "SELECT a.*, p.name AS program_name, p.deadline AS program_deadline, "
        "p.requires_interview AS program_requires_interview, "
        "u.first_name, u.last_name, u.email AS applicant_email "
        "FROM applications a LEFT JOIN programs p ON p.id = a.program_id "
        "JOIN users u ON u.id = a.applicant_id WHERE a.id=?", [application_id])


def change_status(application_id: int, new_status: str, comment: str | None = None,
                  actor_id: int | None = None) -> None:
    application = db.query_one("SELECT id, status, applicant_id FROM applications WHERE id=?",
                               [application_id])
    if application is None:
        raise WorkflowError("Η αίτηση δεν βρέθηκε.")
    old_status = application["status"]
    if new_status not in TRANSITIONS.get(old_status, set()):
        raise WorkflowError(
            f"Η μετάβαση από «{STATUS_LABELS[old_status][0]}» σε "
            f"«{STATUS_LABELS.get(new_status, (new_status,))[0]}» δεν επιτρέπεται.")
    now = db.utcnow()
    db.execute("UPDATE applications SET status=?, updated_at=? WHERE id=?",
               [new_status, now, application_id])
    db.execute("INSERT INTO status_history (application_id, old_status, new_status, comment, "
               "changed_by, created_at) VALUES (?,?,?,?,?,?)",
               [application_id, old_status, new_status, comment, actor_id, now])

    message = _APPLICANT_MESSAGES.get(new_status)
    if message and actor_id != application["applicant_id"]:
        notifications.notify(application["applicant_id"],
                             f"Αίτηση: {STATUS_LABELS[new_status][0]}", message,
                             url_for("applicant.status", app_id=application_id))
    if new_status == "COMPLETE":
        notifications.notify_role("evaluator", "Νέα αίτηση προς αξιολόγηση",
                                  "Μια αίτηση πέρασε τον έλεγχο πληρότητας.",
                                  url_for("evaluator.review", app_id=application_id))


def create_draft(applicant_id: int) -> int:
    now = db.utcnow()
    application_id = db.execute(
        "INSERT INTO applications (applicant_id, status, current_step, created_at, updated_at) "
        "VALUES (?, 'DRAFT', 1, ?, ?)", [applicant_id, now, now]).lastrowid
    db.execute("INSERT INTO status_history (application_id, old_status, new_status, comment, "
               "changed_by, created_at) VALUES (?, NULL, 'DRAFT', ?, ?, ?)",
               [application_id, "Δημιουργία αίτησης.", applicant_id, now])
    return application_id


def delete_draft(application) -> None:
    if application["status"] != "DRAFT" or application["protocol_no"]:
        raise WorkflowError("Μόνο αιτήσεις που δεν έχουν υποβληθεί ποτέ μπορούν να διαγραφούν.")
    documents.delete_all(application["id"])
    db.execute("DELETE FROM applications WHERE id=?", [application["id"]])


def submission_blockers(application) -> list[str]:
    """Reasons that prevent submitting right now (empty when none)."""
    blockers = []
    program = db.query_one("SELECT * FROM programs WHERE id=?", [application["program_id"]]) \
        if application["program_id"] else None
    if program is None:
        blockers.append("Επιλέξτε πρόγραμμα σπουδών στο βήμα 1.")
        return blockers
    if not programs.is_open(program):
        blockers.append(f"Η προθεσμία υποβολής για το πρόγραμμα «{program['name']}» έχει λήξει "
                        f"ή το πρόγραμμα δεν δέχεται αιτήσεις.")
    duplicate = db.query_one(
        "SELECT id FROM applications WHERE applicant_id=? AND program_id=? AND id<>? "
        "AND status NOT IN ('DRAFT', 'REJECTED')",
        [application["applicant_id"], application["program_id"], application["id"]])
    if duplicate:
        blockers.append("Έχετε ήδη υποβάλει αίτηση για αυτό το πρόγραμμα.")
    return blockers


def submit(application, retention_consent: bool) -> None:
    """DRAFT -> SUBMITTED -> AI_CHECKING. The caller runs the check next."""
    if application["status"] != "DRAFT":
        raise WorkflowError("Η αίτηση έχει ήδη υποβληθεί.")
    blockers = submission_blockers(application)
    if blockers:
        raise WorkflowError(" ".join(blockers))
    now = db.utcnow()
    protocol = application["protocol_no"] or f"ΜΠΣ-{now[:4]}-{application['id']:05d}"
    db.execute(
        "UPDATE applications SET gdpr_consent=1, gdpr_consent_date=?, data_retention_consent=?, "
        "submitted_at=?, protocol_no=?, current_step=4 WHERE id=?",
        [now, int(retention_consent), now, protocol, application["id"]])
    db.execute("UPDATE users SET gdpr_consent=1, gdpr_consent_date=COALESCE(gdpr_consent_date, ?) "
               "WHERE id=?", [now, application["applicant_id"]])
    audit.record("consent_given", application["applicant_id"],
                 f"Συγκατάθεση κατά την υποβολή της αίτησης {protocol}.")
    change_status(application["id"], "SUBMITTED", "Υποβολή αίτησης.", application["applicant_id"])
    change_status(application["id"], "AI_CHECKING", "Έναρξη αυτόματου ελέγχου πληρότητας.", None)


def reopen(application) -> None:
    """INCOMPLETE -> DRAFT so the applicant can correct and resubmit."""
    if application["status"] != "INCOMPLETE":
        raise WorkflowError("Μόνο ελλιπείς αιτήσεις μπορούν να διορθωθούν.")
    change_status(application["id"], "DRAFT", "Ο υποψήφιος άνοιξε την αίτηση για διόρθωση.",
                  application["applicant_id"])


def accepted_count(program_id: int) -> int:
    return db.scalar("SELECT COUNT(*) FROM applications WHERE program_id=? AND status='ACCEPTED'",
                     [program_id]) or 0
