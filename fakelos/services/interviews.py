"""Interview slots and bookings."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

from flask import url_for

from .. import db
from . import notifications, workflow


class InterviewError(ValueError):
    pass


def _parse_time(text: str) -> int:
    try:
        parsed = datetime.strptime(text.strip(), "%H:%M")
    except ValueError:
        raise InterviewError("Δώστε τις ώρες στη μορφή ΩΩ:ΛΛ.") from None
    return parsed.hour * 60 + parsed.minute


def create_slots(program_id: int | None, slot_date: str, start: str, end: str, duration: int,
                 location: str, created_by: int) -> int:
    """Split ``start``–``end`` into consecutive slots; return how many were added."""
    try:
        day = date.fromisoformat(slot_date)
    except ValueError:
        raise InterviewError("Δώστε έγκυρη ημερομηνία.") from None
    if day < date.today():
        raise InterviewError("Η ημερομηνία έχει περάσει.")
    if not 10 <= duration <= 180:
        raise InterviewError("Η διάρκεια πρέπει να είναι από 10 έως 180 λεπτά.")
    begin, finish = _parse_time(start), _parse_time(end)
    if finish - begin < duration:
        raise InterviewError("Το διάστημα δεν χωρά ούτε μία συνέντευξη αυτής της διάρκειας.")
    created = 0
    minute = begin
    while minute + duration <= finish:
        try:
            db.execute(
                "INSERT INTO interview_slots (program_id, slot_date, slot_time, duration_minutes, "
                "location, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                [program_id, slot_date, f"{minute // 60:02d}:{minute % 60:02d}", duration,
                 location, created_by, db.utcnow()])
            created += 1
        except sqlite3.IntegrityError:
            pass                                    # the same slot already exists
        minute += duration
    return created


def delete_slot(slot) -> None:
    if slot["booked_count"] > 0:
        raise InterviewError("Η ώρα έχει ήδη κλειστεί από υποψήφιο και δεν μπορεί να διαγραφεί.")
    db.execute("DELETE FROM interview_slots WHERE id=?", [slot["id"]])


def require(application_id: int, actor_id: int | None, comment: str) -> None:
    """Move an evaluated application to INTERVIEW_REQUIRED."""
    workflow.change_status(application_id, "INTERVIEW_REQUIRED", comment, actor_id)
    db.execute("INSERT INTO interviews (application_id, status, created_at) VALUES (?, 'pending', ?) "
               "ON CONFLICT (application_id) DO UPDATE SET status='pending', slot_id=NULL, "
               "scheduled_date=NULL, scheduled_time=NULL", [application_id, db.utcnow()])


def available_slots(program_id: int | None):
    return db.query(
        "SELECT * FROM interview_slots WHERE (program_id=? OR program_id IS NULL) "
        "AND booked_count < max_candidates AND slot_date >= ? ORDER BY slot_date, slot_time",
        [program_id, date.today().isoformat()])


def book(application, slot_id: int, notes: str) -> sqlite3.Row:
    """Reserve a slot for the application (atomic: a slot cannot be overbooked)."""
    if application["status"] not in ("INTERVIEW_REQUIRED", "INTERVIEW_SCHEDULED"):
        raise InterviewError("Δεν εκκρεμεί συνέντευξη για αυτή την αίτηση.")
    interview = db.query_one("SELECT * FROM interviews WHERE application_id=?", [application["id"]])
    if interview is None:
        raise InterviewError("Δεν εκκρεμεί συνέντευξη για αυτή την αίτηση.")
    if interview["slot_id"] == slot_id:
        raise InterviewError("Έχετε ήδη κλείσει αυτή την ώρα.")
    slot = db.query_one(
        "SELECT * FROM interview_slots WHERE id=? AND (program_id=? OR program_id IS NULL) "
        "AND slot_date >= ?", [slot_id, application["program_id"], date.today().isoformat()])
    if slot is None:
        raise InterviewError("Η ώρα που επιλέξατε δεν είναι διαθέσιμη.")
    taken = db.execute("UPDATE interview_slots SET booked_count = booked_count + 1 "
                       "WHERE id=? AND booked_count < max_candidates", [slot_id])
    if taken.rowcount != 1:
        raise InterviewError("Την ώρα αυτή μόλις την έκλεισε άλλος υποψήφιος. Επιλέξτε άλλη.")
    if interview["slot_id"]:
        _release(interview["slot_id"])
    db.execute(
        "UPDATE interviews SET slot_id=?, scheduled_date=?, scheduled_time=?, duration_minutes=?, "
        "location=?, status='confirmed', notes=? WHERE id=?",
        [slot_id, slot["slot_date"], slot["slot_time"], slot["duration_minutes"],
         slot["location"], notes, interview["id"]])
    when = f"{slot['slot_date']} {slot['slot_time']}"
    if application["status"] == "INTERVIEW_REQUIRED":
        workflow.change_status(application["id"], "INTERVIEW_SCHEDULED",
                               f"Κράτηση συνέντευξης: {when}.", application["applicant_id"])
    else:
        db.execute("INSERT INTO status_history (application_id, old_status, new_status, comment, "
                   "changed_by, created_at) VALUES (?,?,?,?,?,?)",
                   [application["id"], "INTERVIEW_SCHEDULED", "INTERVIEW_SCHEDULED",
                    f"Αλλαγή ώρας συνέντευξης: {when}.", application["applicant_id"], db.utcnow()])
    notifications.notify_role("admin", "Κράτηση συνέντευξης",
                              f"Αίτηση {application['protocol_no']}: {when}.",
                              url_for("admin.interviews"))
    return slot


def _release(slot_id: int) -> None:
    db.execute("UPDATE interview_slots SET booked_count = MAX(0, booked_count - 1) WHERE id=?", [slot_id])


def complete(interview, notes: str, actor_id: int) -> None:
    if interview["status"] != "confirmed":
        raise InterviewError("Μόνο κλεισμένες συνεντεύξεις μπορούν να ολοκληρωθούν.")
    db.execute("UPDATE interviews SET status='completed', evaluator_notes=? WHERE id=?",
               [notes, interview["id"]])
    workflow.change_status(interview["application_id"], "INTERVIEWED",
                           "Η συνέντευξη ολοκληρώθηκε.", actor_id)


def cancel(interview, notes: str, actor_id: int) -> None:
    """Cancel a booked interview: the slot is freed and the applicant books again."""
    if interview["status"] != "confirmed":
        raise InterviewError("Μόνο κλεισμένες συνεντεύξεις μπορούν να ακυρωθούν.")
    if interview["slot_id"]:
        _release(interview["slot_id"])
    db.execute("UPDATE interviews SET status='pending', slot_id=NULL, scheduled_date=NULL, "
               "scheduled_time=NULL, evaluator_notes=? WHERE id=?", [notes, interview["id"]])
    workflow.change_status(interview["application_id"], "INTERVIEW_REQUIRED",
                           "Η συνέντευξη ακυρώθηκε από τη γραμματεία· απαιτείται νέα κράτηση.", actor_id)
