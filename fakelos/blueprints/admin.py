"""Secretariat area: dossiers, programme configuration, interviews, users,
statistics and the privacy desk."""
from __future__ import annotations

import csv
import io
import json
from datetime import date

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect,
                   render_template, request, url_for)
from werkzeug.security import generate_password_hash

from .. import db, security
from ..constants import (ADMIN_MANUAL, AI_RERUN_STATUSES, ALL_FIELDS,
                         STATUS_LABELS, STATUS_ORDER)
from ..services import (completeness, evaluations, interviews, privacy,
                        programs, stats, workflow)
from .auth import EMAIL_RE, password_problem

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@security.role_required("admin")
def _admins_only():
    """Every view of this blueprint requires the administrator role."""


def _application_or_404(app_id: int):
    application = workflow.get(app_id)
    if application is None or application["status"] == "DRAFT" and not application["protocol_no"]:
        abort(404)                     # never-submitted drafts are private to the applicant
    return application


# --- overview -------------------------------------------------------------
@bp.route("/")
def dashboard():
    recent = db.query(
        "SELECT a.id, a.protocol_no, a.status, a.submitted_at, u.first_name, u.last_name, "
        "p.name AS program_name FROM applications a JOIN users u ON u.id = a.applicant_id "
        "LEFT JOIN programs p ON p.id = a.program_id WHERE a.protocol_no IS NOT NULL "
        "ORDER BY a.updated_at DESC LIMIT 8")
    attention = {
        "incomplete": db.scalar("SELECT COUNT(*) FROM applications WHERE status='INCOMPLETE'"),
        "decision": db.scalar("SELECT COUNT(*) FROM applications WHERE status IN ('EVALUATED','INTERVIEWED')"),
        "manual_docs": db.scalar(
            "SELECT COUNT(*) FROM documents d JOIN applications a ON a.id = d.application_id "
            "WHERE d.ai_status IN ('unreadable','error') AND a.status NOT IN ('DRAFT','ACCEPTED','REJECTED')"),
        "privacy": db.scalar("SELECT COUNT(*) FROM privacy_requests WHERE status='pending'"),
    }
    return render_template("admin/dashboard.html", overview=stats.overview(), recent=recent,
                           attention=attention, by_program=stats.by_program(),
                           by_status=stats.by_status())


# --- applications -----------------------------------------------------------
def _filtered_applications():
    where, params = ["a.protocol_no IS NOT NULL"], []
    status = request.args.get("status", "")
    program_id = request.args.get("program", type=int)
    term = request.args.get("q", "").strip()
    if status in STATUS_LABELS:
        where.append("a.status=?")
        params.append(status)
    if program_id:
        where.append("a.program_id=?")
        params.append(program_id)
    if term:
        like = f"%{term}%"
        where.append("(u.first_name LIKE ? OR u.last_name LIKE ? OR u.email LIKE ? OR a.protocol_no LIKE ?)")
        params += [like] * 4
    sql = ("FROM applications a JOIN users u ON u.id = a.applicant_id "
           "LEFT JOIN programs p ON p.id = a.program_id WHERE " + " AND ".join(where))
    return sql, params


@bp.route("/applications")
def applications():
    sql, params = _filtered_applications()
    total = db.scalar("SELECT COUNT(*) " + sql, params)
    size = current_app.config["PAGE_SIZE"]
    pages = max(1, -(-total // size))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    rows = db.query(
        "SELECT a.id, a.protocol_no, a.status, a.gpa, a.submitted_at, u.first_name, u.last_name, "
        "u.email, p.name AS program_name, "
        "(SELECT ROUND(AVG(e.average_score), 2) FROM evaluations e WHERE e.application_id = a.id "
        "AND e.is_submitted=1) AS score " + sql +
        " ORDER BY a.submitted_at DESC LIMIT ? OFFSET ?", params + [size, (page - 1) * size])
    return render_template("admin/applications.html", rows=rows, total=total, page=page, pages=pages,
                           programs=db.query("SELECT id, name FROM programs ORDER BY name"),
                           filters={"status": request.args.get("status", ""),
                                    "program": request.args.get("program", type=int),
                                    "q": request.args.get("q", "").strip()})


@bp.route("/applications/export.csv")
def export_applications():
    sql, params = _filtered_applications()
    rows = db.query(
        "SELECT a.protocol_no, u.last_name, u.first_name, u.email, p.name AS program_name, a.status, "
        "a.institution, a.degree_title, a.gpa, a.graduation_year, a.submitted_at, "
        "(SELECT ROUND(AVG(e.average_score), 2) FROM evaluations e WHERE e.application_id = a.id "
        "AND e.is_submitted=1) AS score " + sql + " ORDER BY a.submitted_at", params)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["Αρ. πρωτοκόλλου", "Επώνυμο", "Όνομα", "Email", "Πρόγραμμα", "Κατάσταση",
                     "Ίδρυμα", "Τίτλος πτυχίου", "Βαθμός", "Έτος", "Υποβολή (UTC)", "Βαθμολογία"])
    for row in rows:
        record = list(row)
        record[5] = STATUS_LABELS[row["status"]][0]
        # A cell that starts with a formula character is neutralised
        writer.writerow([f"'{v}" if isinstance(v, str) and v[:1] in "=+-@" else v for v in record])
    return Response("﻿" + buffer.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=aitiseis.csv"})


@bp.route("/applications/<int:app_id>")
def application(app_id: int):
    record = _application_or_404(app_id)
    cfg = programs.get_config(record["program_id"])
    program = cfg["program"]
    return render_template(
        "admin/application.html", app=record,
        documents=db.query("SELECT * FROM documents WHERE application_id=? ORDER BY id", [app_id]),
        labels={doc["doc_type"]: doc["label"] for doc in cfg["documents"]},
        history=db.query(
            "SELECT h.*, u.first_name, u.last_name FROM status_history h "
            "LEFT JOIN users u ON u.id = h.changed_by WHERE h.application_id=? ORDER BY h.id DESC",
            [app_id]),
        interview=db.query_one("SELECT * FROM interviews WHERE application_id=?", [app_id]),
        evaluations=evaluations.summary(app_id), result=completeness.load_result(record),
        manual_targets=[s for s in STATUS_ORDER if s in ADMIN_MANUAL.get(record["status"], set())],
        can_recheck=record["status"] in AI_RERUN_STATUSES,
        places_left=(program["max_positions"] - workflow.accepted_count(program["id"])) if program else None,
        calls=db.query("SELECT c.*, d.original_filename FROM ai_calls c LEFT JOIN documents d "
                       "ON d.id = c.document_id WHERE c.application_id=? ORDER BY c.id DESC", [app_id]))


@bp.route("/applications/<int:app_id>/status", methods=["POST"])
def change_status(app_id: int):
    record = _application_or_404(app_id)
    target = request.form.get("status", "")
    comment = request.form.get("comment", "").strip()[:1000]
    back = redirect(url_for("admin.application", app_id=app_id))
    if target not in ADMIN_MANUAL.get(record["status"], set()):
        flash("Αυτή η αλλαγή κατάστασης δεν επιτρέπεται από εδώ.", "danger")
        return back
    if target in ("REJECTED", "INCOMPLETE") and not comment:
        flash("Γράψτε την αιτιολόγηση· ο υποψήφιος τη βλέπει στην αίτησή του.", "danger")
        return back
    try:
        if target == "ACCEPTED" and record["program_id"]:
            program = db.query_one("SELECT * FROM programs WHERE id=?", [record["program_id"]])
            if workflow.accepted_count(program["id"]) >= program["max_positions"]:
                flash(f"Οι {program['max_positions']} θέσεις του προγράμματος έχουν καλυφθεί.", "danger")
                return back
        if target == "INTERVIEW_REQUIRED":
            interviews.require(app_id, g.user["id"], comment or "Κλήση σε συνέντευξη.")
        else:
            workflow.change_status(app_id, target, comment or None, g.user["id"])
        if target in ("ACCEPTED", "REJECTED"):
            db.execute("UPDATE applications SET decision_note=? WHERE id=?", [comment or None, app_id])
        flash(f"Η αίτηση πέρασε σε «{STATUS_LABELS[target][0]}».", "success")
    except workflow.WorkflowError as exc:
        flash(str(exc), "danger")
    return back


@bp.route("/applications/<int:app_id>/recheck", methods=["POST"])
def recheck(app_id: int):
    record = _application_or_404(app_id)
    if record["status"] not in AI_RERUN_STATUSES:
        flash("Ο έλεγχος πληρότητας επαναλαμβάνεται μόνο σε πλήρεις ή ελλιπείς αιτήσεις.", "warning")
    else:
        workflow.change_status(app_id, "AI_CHECKING", "Επανάληψη ελέγχου από τη γραμματεία.", g.user["id"])
        db.commit()
        result = completeness.run_check(app_id, g.user["id"])
        flash("Ο έλεγχος επαναλήφθηκε: " + ("πλήρης αίτηση." if result["is_complete"]
                                            else f"{len(result['issues'])} προβλήματα."), "info")
    return redirect(url_for("admin.application", app_id=app_id))


@bp.route("/documents/<int:doc_id>/verdict", methods=["POST"])
def document_verdict(doc_id: int):
    """A member of the secretariat overrides the automatic verdict."""
    document = db.query_one("SELECT * FROM documents WHERE id=?", [doc_id])
    if document is None:
        abort(404)
    _application_or_404(document["application_id"])
    verdict = request.form.get("verdict", "")
    comment = request.form.get("comment", "").strip()[:500]
    if verdict not in ("valid", "mismatch"):
        abort(400)
    if verdict == "mismatch" and not comment:
        flash("Γράψτε τι δεν είναι σωστό στο έγγραφο.", "danger")
    else:
        name = f"{g.user['first_name']} {g.user['last_name']}"
        note = comment or "Το έγγραφο ελέγχθηκε και έγινε δεκτό."
        db.execute("UPDATE documents SET ai_status=?, ai_comment=?, ai_engine='manual', "
                   "ai_confidence=NULL, ai_checked_at=? WHERE id=?",
                   [verdict, f"Έλεγχος από τη γραμματεία ({name}): {note}", db.utcnow(), doc_id])
        flash("Η κρίση για το έγγραφο καταχωρίστηκε.", "success")
    return redirect(url_for("admin.application", app_id=document["application_id"]) + "#documents")


# --- programmes -------------------------------------------------------------
def _parse_program_form() -> tuple[dict, list[str]]:
    errors = []
    name = request.form.get("name", "").strip()
    if not name:
        errors.append("Δώστε όνομα προγράμματος.")
    try:
        positions = int(request.form.get("max_positions", "40"))
        if not 1 <= positions <= 1000:
            raise ValueError
    except ValueError:
        positions = 40
        errors.append("Οι θέσεις πρέπει να είναι από 1 έως 1000.")
    try:
        min_gpa = float(request.form.get("min_gpa", "5").replace(",", "."))
        if not 0 <= min_gpa <= 10:
            raise ValueError
    except ValueError:
        min_gpa = 5.0
        errors.append("Ο ελάχιστος βαθμός πρέπει να είναι από 0 έως 10.")
    deadline = request.form.get("deadline", "").strip() or None
    if deadline:
        try:
            date.fromisoformat(deadline)
        except ValueError:
            deadline = None
            errors.append("Η προθεσμία δεν είναι έγκυρη ημερομηνία.")
    return {"name": name, "description": request.form.get("description", "").strip(),
            "max_positions": positions, "min_gpa": min_gpa, "deadline": deadline,
            "requires_interview": bool(request.form.get("requires_interview"))}, errors


@bp.route("/programs", methods=["GET", "POST"])
def program_list():
    if request.method == "POST":
        data, errors = _parse_program_form()
        if errors:
            for message in errors:
                flash(message, "danger")
        else:
            program_id = programs.create_program(
                data["name"], data["description"], data["max_positions"], data["deadline"],
                data["min_gpa"], data["requires_interview"])
            flash("Το πρόγραμμα δημιουργήθηκε με τα προεπιλεγμένα δικαιολογητικά. "
                  "Προσαρμόστε τα παρακάτω.", "success")
            return redirect(url_for("admin.program_settings", program_id=program_id))
    return render_template("admin/programs.html", programs=stats.by_program())


def _program_or_404(program_id: int):
    program = db.query_one("SELECT * FROM programs WHERE id=?", [program_id])
    if program is None:
        abort(404)
    return program


@bp.route("/programs/<int:program_id>")
def program_settings(program_id: int):
    program = _program_or_404(program_id)
    return render_template(
        "admin/program_settings.html", program=program,
        documents=db.query("SELECT * FROM program_documents WHERE program_id=? "
                           "ORDER BY sort_order, id", [program_id]),
        required=programs.required_fields(program),
        application_count=db.scalar("SELECT COUNT(*) FROM applications WHERE program_id=? "
                                    "AND protocol_no IS NOT NULL", [program_id]))


@bp.route("/programs/<int:program_id>/parameters", methods=["POST"])
def program_parameters(program_id: int):
    _program_or_404(program_id)
    data, errors = _parse_program_form()
    if errors:
        for message in errors:
            flash(message, "danger")
    else:
        fields = [name for name in request.form.getlist("required_fields") if name in ALL_FIELDS]
        if "program_id" not in fields:
            fields.insert(0, "program_id")
        db.execute(
            "UPDATE programs SET name=?, description=?, max_positions=?, deadline=?, min_gpa=?, "
            "requires_interview=?, requires_tertiary=?, ai_verify_enabled=?, is_active=?, "
            "required_fields=? WHERE id=?",
            [data["name"], data["description"], data["max_positions"], data["deadline"],
             data["min_gpa"], int(data["requires_interview"]),
             int(bool(request.form.get("requires_tertiary"))),
             int(bool(request.form.get("ai_verify_enabled"))),
             int(bool(request.form.get("is_active"))), json.dumps(fields), program_id])
        flash("Οι παράμετροι του προγράμματος αποθηκεύτηκαν.", "success")
    return redirect(url_for("admin.program_settings", program_id=program_id))


@bp.route("/programs/<int:program_id>/documents", methods=["POST"])
def program_document_add(program_id: int):
    _program_or_404(program_id)
    label = request.form.get("label", "").strip()[:120]
    code = programs.slugify_doc_type(request.form.get("doc_type", "") or "")
    if not code:
        code = programs.slugify_doc_type("doc_" + str(db.scalar(
            "SELECT COALESCE(MAX(id), 0) + 1 FROM program_documents")))
    if not label:
        flash("Δώστε ονομασία για το δικαιολογητικό.", "danger")
    elif db.query_one("SELECT id FROM program_documents WHERE program_id=? AND doc_type=?",
                      [program_id, code]):
        flash(f"Υπάρχει ήδη δικαιολογητικό με κωδικό «{code}» σε αυτό το πρόγραμμα.", "danger")
    else:
        programs.add_document(program_id, code, label, bool(request.form.get("is_required")),
                              bool(request.form.get("ai_verify")),
                              bool(request.form.get("verify_identity")),
                              request.form.get("expected_content", "").strip()[:1000])
        flash(f"Το δικαιολογητικό «{label}» προστέθηκε.", "success")
    return redirect(url_for("admin.program_settings", program_id=program_id) + "#documents")


@bp.route("/programs/<int:program_id>/documents/<int:doc_cfg_id>", methods=["POST"])
def program_document_update(program_id: int, doc_cfg_id: int):
    row = db.query_one("SELECT * FROM program_documents WHERE id=? AND program_id=?",
                       [doc_cfg_id, program_id])
    if row is None:
        abort(404)
    if request.form.get("action") == "delete":
        db.execute("DELETE FROM program_documents WHERE id=?", [doc_cfg_id])
        flash(f"Το δικαιολογητικό «{row['label']}» αφαιρέθηκε από το πρόγραμμα.", "info")
    else:
        label = request.form.get("label", "").strip()[:120] or row["label"]
        db.execute(
            "UPDATE program_documents SET label=?, is_required=?, ai_verify=?, verify_identity=?, "
            "expected_content=? WHERE id=?",
            [label, int(bool(request.form.get("is_required"))), int(bool(request.form.get("ai_verify"))),
             int(bool(request.form.get("verify_identity"))),
             request.form.get("expected_content", "").strip()[:1000] or None, doc_cfg_id])
        flash(f"Το δικαιολογητικό «{label}» ενημερώθηκε.", "success")
    return redirect(url_for("admin.program_settings", program_id=program_id) + "#documents")


# --- interviews -------------------------------------------------------------
@bp.route("/interviews", endpoint="interviews")
def interview_list():
    slots = db.query(
        "SELECT s.*, p.name AS program_name FROM interview_slots s "
        "LEFT JOIN programs p ON p.id = s.program_id WHERE s.slot_date >= ? "
        "ORDER BY s.slot_date, s.slot_time", [date.today().isoformat()])
    booked = db.query(
        "SELECT i.*, a.protocol_no, a.status AS app_status, u.first_name, u.last_name, "
        "p.name AS program_name FROM interviews i JOIN applications a ON a.id = i.application_id "
        "JOIN users u ON u.id = a.applicant_id LEFT JOIN programs p ON p.id = a.program_id "
        "ORDER BY CASE i.status WHEN 'confirmed' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, "
        "i.scheduled_date, i.scheduled_time")
    return render_template("admin/interviews.html", slots=slots, interviews=booked,
                           programs=db.query("SELECT id, name FROM programs WHERE is_active=1 ORDER BY name"))



@bp.route("/interviews/slots", methods=["POST"])
def slots_create():
    try:
        created = interviews.create_slots(
            request.form.get("program_id", type=int), request.form.get("slot_date", ""),
            request.form.get("start_time", ""), request.form.get("end_time", ""),
            request.form.get("duration", 30, type=int) or 30,
            request.form.get("location", "").strip()[:120] or "Θα ανακοινωθεί", g.user["id"])
        flash(f"Προστέθηκαν {created} ώρες συνέντευξης." if created
              else "Οι ώρες αυτές υπάρχουν ήδη.", "success" if created else "info")
    except interviews.InterviewError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.interviews"))


@bp.route("/interviews/slots/<int:slot_id>/delete", methods=["POST"])
def slot_delete(slot_id: int):
    slot = db.query_one("SELECT * FROM interview_slots WHERE id=?", [slot_id])
    if slot is None:
        abort(404)
    try:
        interviews.delete_slot(slot)
        flash("Η ώρα διαγράφηκε.", "info")
    except interviews.InterviewError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.interviews"))


@bp.route("/interviews/<int:interview_id>", methods=["POST"])
def interview_update(interview_id: int):
    record = db.query_one("SELECT * FROM interviews WHERE id=?", [interview_id])
    if record is None:
        abort(404)
    notes = request.form.get("notes", "").strip()[:2000]
    try:
        if request.form.get("action") == "complete":
            interviews.complete(record, notes, g.user["id"])
            flash("Η συνέντευξη καταχωρίστηκε ως ολοκληρωμένη.", "success")
        elif request.form.get("action") == "cancel":
            interviews.cancel(record, notes, g.user["id"])
            flash("Η συνέντευξη ακυρώθηκε· ο υποψήφιος θα κλείσει νέα ώρα.", "info")
        else:
            abort(400)
    except (interviews.InterviewError, workflow.WorkflowError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.interviews"))


# --- users ------------------------------------------------------------------
@bp.route("/users", methods=["GET", "POST"])
def users():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        first, last = request.form.get("first_name", "").strip(), request.form.get("last_name", "").strip()
        role, password = request.form.get("role", ""), request.form.get("password", "")
        problem = password_problem(password)
        if not first or not last or not EMAIL_RE.match(email):
            flash("Συμπληρώστε όνομα, επώνυμο και έγκυρο email.", "danger")
        elif role not in ("evaluator", "admin"):
            flash("Από εδώ δημιουργούνται μόνο λογαριασμοί προσωπικού.", "danger")
        elif problem:
            flash(problem, "danger")
        elif db.query_one("SELECT id FROM users WHERE email=?", [email]):
            flash("Υπάρχει ήδη λογαριασμός με αυτό το email.", "danger")
        else:
            db.execute("INSERT INTO users (email, password_hash, first_name, last_name, role, "
                       "created_at) VALUES (?,?,?,?,?,?)",
                       [email, generate_password_hash(password), first, last, role, db.utcnow()])
            flash(f"Ο λογαριασμός του/της {first} {last} δημιουργήθηκε.", "success")
        return redirect(url_for("admin.users"))
    role = request.args.get("role", "")
    rows = db.query(
        "SELECT u.*, (SELECT COUNT(*) FROM applications a WHERE a.applicant_id = u.id "
        "AND a.protocol_no IS NOT NULL) AS applications FROM users u "
        + ("WHERE u.role=? " if role in ("applicant", "evaluator", "admin") else "")
        + "ORDER BY u.role, u.last_name", [role] if role in ("applicant", "evaluator", "admin") else [])
    return render_template("admin/users.html", users=rows, role=role)


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
def user_toggle(user_id: int):
    user = db.query_one("SELECT * FROM users WHERE id=?", [user_id])
    if user is None:
        abort(404)
    if user["id"] == g.user["id"]:
        flash("Δεν μπορείτε να απενεργοποιήσετε τον δικό σας λογαριασμό.", "danger")
    elif user["email"].endswith("@invalid"):
        flash("Ο λογαριασμός έχει διαγραφεί κατόπιν αιτήματος και δεν επανενεργοποιείται.", "danger")
    else:
        db.execute("UPDATE users SET is_active=? WHERE id=?", [0 if user["is_active"] else 1, user_id])
        flash("Ο λογαριασμός " + ("απενεργοποιήθηκε." if user["is_active"] else "ενεργοποιήθηκε."), "info")
    return redirect(url_for("admin.users"))


# --- statistics ---------------------------------------------------------------
@bp.route("/statistics")
def statistics():
    return render_template("admin/stats.html", overview=stats.overview(), by_status=stats.by_status(),
                           by_program=stats.by_program(), monthly=stats.monthly_submissions(),
                           checks=stats.document_checks())


# --- privacy desk ---------------------------------------------------------------
@bp.route("/privacy", endpoint="privacy")
def privacy_desk():
    requests_ = db.query(
        "SELECT r.*, u.first_name, u.last_name, u.email FROM privacy_requests r "
        "JOIN users u ON u.id = r.user_id ORDER BY CASE r.status WHEN 'pending' THEN 0 ELSE 1 END, "
        "r.id DESC")
    log = db.query(
        "SELECT l.*, s.first_name AS s_first, s.last_name AS s_last, "
        "a.first_name AS a_first, a.last_name AS a_last FROM audit_log l "
        "LEFT JOIN users s ON s.id = l.user_id LEFT JOIN users a ON a.id = l.actor_id "
        "ORDER BY l.id DESC LIMIT 60")
    calls = db.query(
        "SELECT c.*, a.protocol_no, d.original_filename FROM ai_calls c "
        "LEFT JOIN applications a ON a.id = c.application_id "
        "LEFT JOIN documents d ON d.id = c.document_id ORDER BY c.id DESC LIMIT 40")
    expired = db.scalar(
        "SELECT COUNT(*) FROM applications WHERE status IN ('ACCEPTED','REJECTED') "
        "AND data_retention_consent=0 AND institution IS NOT NULL "
        "AND updated_at < datetime('now', ?)", [f"-{30 * current_app.config['RETENTION_MONTHS']} days"])
    return render_template("admin/privacy.html", requests=requests_, log=log, calls=calls,
                           expired=expired, retention=current_app.config["RETENTION_MONTHS"])



@bp.route("/privacy/requests/<int:request_id>", methods=["POST"])
def privacy_decide(request_id: int):
    record = db.query_one("SELECT * FROM privacy_requests WHERE id=?", [request_id])
    if record is None:
        abort(404)
    try:
        privacy.decide_request(record, request.form.get("decision") == "approve",
                               request.form.get("reason", "")[:1000], g.user)
        flash("Το αίτημα διεκπεραιώθηκε.", "success")
    except privacy.PrivacyError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin.privacy"))


@bp.route("/privacy/purge", methods=["POST"])
def privacy_purge():
    count = privacy.purge_expired(current_app.config["RETENTION_MONTHS"])
    flash(f"Διαγράφηκαν τα προσωπικά δεδομένα {count} αιτήσεων που είχαν ξεπεράσει την περίοδο "
          f"διατήρησης." if count else "Καμία αίτηση δεν έχει ξεπεράσει την περίοδο διατήρησης.", "info")
    return redirect(url_for("admin.privacy"))
