"""Applicant area: the application wizard, its progress, the interview
booking and the privacy page."""
from __future__ import annotations

import json
import re
from datetime import date

from flask import (Blueprint, Response, abort, flash, g, redirect,
                   render_template, request, url_for)

from .. import db, security
from ..constants import ENGLISH_LEVELS
from ..services import (audit, completeness, documents, interviews, privacy,
                        programs, workflow)

bp = Blueprint("applicant", __name__, url_prefix="/applicant")

PHONE_RE = re.compile(r"^\+?[\d\s\-()]{10,20}$")


@bp.before_request
@security.role_required("applicant")
def _applicants_only():
    """Every view of this blueprint requires the applicant role."""


def own_application(app_id: int, editable: bool = False):
    """The applicant's own application, or 404. Other people's applications
    are indistinguishable from missing ones."""
    application = workflow.get(app_id)
    if application is None or application["applicant_id"] != g.user["id"]:
        abort(404)
    if editable and application["status"] != "DRAFT":
        flash("Η αίτηση έχει υποβληθεί και δεν μπορεί να αλλάξει.", "warning")
        abort(redirect(url_for("applicant.status", app_id=app_id)))
    return application


def _open_programs():
    return [p for p in db.query("SELECT * FROM programs WHERE is_active=1 ORDER BY name")
            if programs.is_open(p)]


# --- overview -------------------------------------------------------------
@bp.route("/")
def dashboard():
    applications = db.query(
        "SELECT a.*, p.name AS program_name, p.deadline AS program_deadline, "
        "(SELECT COUNT(*) FROM documents d WHERE d.application_id = a.id) AS doc_count "
        "FROM applications a LEFT JOIN programs p ON p.id = a.program_id "
        "WHERE a.applicant_id=? ORDER BY a.updated_at DESC", [g.user["id"]])
    interview_rows = db.query(
        "SELECT i.*, a.protocol_no FROM interviews i JOIN applications a ON a.id = i.application_id "
        "WHERE a.applicant_id=? AND i.status='confirmed'", [g.user["id"]])
    return render_template("applicant/dashboard.html", applications=applications,
                           open_programs=_open_programs(), interviews=interview_rows)


@bp.route("/applications")
def applications():
    rows = db.query(
        "SELECT a.*, p.name AS program_name, "
        "(SELECT COUNT(*) FROM documents d WHERE d.application_id = a.id) AS doc_count "
        "FROM applications a LEFT JOIN programs p ON p.id = a.program_id "
        "WHERE a.applicant_id=? ORDER BY a.created_at DESC", [g.user["id"]])
    return render_template("applicant/applications.html", applications=rows)


@bp.route("/applications/new", methods=["POST"])
def new_application():
    drafts = db.scalar("SELECT COUNT(*) FROM applications WHERE applicant_id=? AND status='DRAFT'",
                       [g.user["id"]])
    if drafts >= 5:
        flash("Έχετε ήδη πέντε πρόχειρες αιτήσεις. Ολοκληρώστε ή διαγράψτε κάποια.", "warning")
        return redirect(url_for("applicant.applications"))
    app_id = workflow.create_draft(g.user["id"])
    program_id = request.form.get("program_id", type=int)
    if program_id and db.query_one("SELECT id FROM programs WHERE id=? AND is_active=1", [program_id]):
        db.execute("UPDATE applications SET program_id=? WHERE id=?", [program_id, app_id])
    return redirect(url_for("applicant.step1", app_id=app_id))


@bp.route("/applications/<int:app_id>/delete", methods=["POST"])
def delete_application(app_id: int):
    application = own_application(app_id)
    try:
        workflow.delete_draft(application)
        flash("Η πρόχειρη αίτηση διαγράφηκε.", "info")
    except workflow.WorkflowError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("applicant.applications"))


# --- wizard ---------------------------------------------------------------
def _advance(app_id: int, step: int) -> None:
    db.execute("UPDATE applications SET current_step=MAX(current_step, ?), updated_at=? WHERE id=?",
               [step, db.utcnow(), app_id])


@bp.route("/applications/<int:app_id>/step/1", methods=["GET", "POST"])
def step1(app_id: int):
    application = own_application(app_id, editable=True)
    open_programs = _open_programs()
    errors: dict[str, str] = {}
    values = dict(application)
    if request.method == "POST":
        form = {key: request.form.get(key, "").strip() for key in
                ("phone", "date_of_birth", "gender", "nationality", "address", "id_number")}
        program_id = request.form.get("program_id", type=int)
        values.update(form, program_id=program_id)
        if program_id is None or not any(p["id"] == program_id for p in open_programs):
            errors["program_id"] = "Επιλέξτε ένα πρόγραμμα που δέχεται αιτήσεις."
        if form["phone"] and not PHONE_RE.match(form["phone"]):
            errors["phone"] = "Δώστε έγκυρο αριθμό τηλεφώνου (τουλάχιστον 10 ψηφία)."
        if form["date_of_birth"]:
            try:
                born = date.fromisoformat(form["date_of_birth"])
                age = (date.today() - born).days / 365.25
                if not 17 <= age <= 100:
                    errors["date_of_birth"] = "Ελέγξτε την ημερομηνία γέννησης."
            except ValueError:
                errors["date_of_birth"] = "Η ημερομηνία δεν είναι έγκυρη."
        if form["gender"] not in ("", "male", "female", "other"):
            form["gender"] = ""
        if not errors:
            db.execute(
                "UPDATE applications SET program_id=?, phone=?, date_of_birth=?, gender=?, "
                "nationality=?, address=?, id_number=? WHERE id=?",
                [program_id] + [form[k] or None for k in
                                ("phone", "date_of_birth", "gender", "nationality", "address",
                                 "id_number")] + [app_id])
            _advance(app_id, 2)
            return redirect(url_for("applicant.step2", app_id=app_id))
        flash("Διορθώστε τα σημειωμένα πεδία για να συνεχίσετε.", "danger")
    cfg = programs.get_config(values.get("program_id"))
    return render_template("applicant/step1.html", app=application, values=values, errors=errors,
                           programs=open_programs, required=cfg["required_fields"], step=1), \
        (400 if errors else 200)


@bp.route("/applications/<int:app_id>/step/2", methods=["GET", "POST"])
def step2(app_id: int):
    application = own_application(app_id, editable=True)
    cfg = programs.get_config(application["program_id"])
    errors: dict[str, str] = {}
    values = dict(application)
    if request.method == "POST":
        form = {key: request.form.get(key, "").strip() for key in
                ("institution", "degree_title", "gpa", "graduation_year", "english_level",
                 "english_cert", "work_experience")}
        values.update(form)
        gpa = year = None
        if form["gpa"]:
            try:
                gpa = round(float(form["gpa"].replace(",", ".")), 2)
                if not 0 <= gpa <= 10:
                    raise ValueError
            except ValueError:
                errors["gpa"] = "Ο βαθμός πρέπει να είναι αριθμός από 0 έως 10 (π.χ. 7,85)."
        if form["graduation_year"]:
            try:
                year = int(form["graduation_year"])
                if not 1960 <= year <= date.today().year + 1:
                    raise ValueError
            except ValueError:
                errors["graduation_year"] = f"Δώστε έτος από 1960 έως {date.today().year + 1}."
        if form["english_level"] and form["english_level"] not in ENGLISH_LEVELS:
            form["english_level"] = ""
        if len(form["work_experience"]) > 4000:
            errors["work_experience"] = "Το κείμενο ξεπερνά τους 4.000 χαρακτήρες."
        if not errors:
            db.execute(
                "UPDATE applications SET institution=?, degree_title=?, gpa=?, graduation_year=?, "
                "english_level=?, english_cert=?, work_experience=? WHERE id=?",
                [form["institution"] or None, form["degree_title"] or None, gpa, year,
                 form["english_level"] or None, form["english_cert"] or None,
                 form["work_experience"] or None, app_id])
            _advance(app_id, 3)
            return redirect(url_for("applicant.step3", app_id=app_id))
        flash("Διορθώστε τα σημειωμένα πεδία για να συνεχίσετε.", "danger")
    return render_template("applicant/step2.html", app=application, values=values, errors=errors,
                           required=cfg["required_fields"], min_gpa=cfg["min_gpa"],
                           english_levels=ENGLISH_LEVELS, step=2), (400 if errors else 200)


@bp.route("/applications/<int:app_id>/step/3", methods=["GET", "POST"])
def step3(app_id: int):
    application = own_application(app_id, editable=True)
    cfg = programs.get_config(application["program_id"])
    allowed_types = {doc["doc_type"] for doc in cfg["documents"]}
    if request.method == "POST":
        doc_type = request.form.get("doc_type", "")
        if doc_type not in allowed_types:
            abort(400)
        try:
            documents.save(app_id, doc_type, request.files.get("file"))
            _advance(app_id, 3)
            flash("Το αρχείο αποθηκεύτηκε.", "success")
        except documents.UploadError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("applicant.step3", app_id=app_id) + f"#doc-{doc_type}")
    uploaded = {doc["doc_type"]: doc for doc in
                db.query("SELECT * FROM documents WHERE application_id=?", [app_id])}
    return render_template("applicant/step3.html", app=application, config=cfg, uploaded=uploaded,
                           step=3)


@bp.route("/applications/<int:app_id>/documents/<int:doc_id>/delete", methods=["POST"])
def delete_document(app_id: int, doc_id: int):
    own_application(app_id, editable=True)
    document = db.query_one("SELECT * FROM documents WHERE id=? AND application_id=?", [doc_id, app_id])
    if document is None:
        abort(404)
    documents.delete(document)
    flash("Το αρχείο αφαιρέθηκε.", "info")
    return redirect(url_for("applicant.step3", app_id=app_id))


def _preview(application, cfg) -> dict:
    """What is still missing, shown before submission."""
    from ..constants import ALL_FIELDS
    uploaded = {row["doc_type"] for row in
                db.query("SELECT doc_type FROM documents WHERE application_id=?", [application["id"]])}
    return {
        "missing_fields": [ALL_FIELDS[name] for name in cfg["required_fields"]
                           if application[name] in (None, "")],
        "missing_docs": [doc["label"] for doc in cfg["documents"]
                         if doc["is_required"] and doc["doc_type"] not in uploaded],
    }


@bp.route("/applications/<int:app_id>/review", methods=["GET", "POST"])
def review(app_id: int):
    application = own_application(app_id, editable=True)
    cfg = programs.get_config(application["program_id"])
    blockers = workflow.submission_blockers(application)
    if request.method == "POST":
        if not request.form.get("gdpr_consent"):
            flash("Για την υποβολή χρειάζεται η συγκατάθεσή σας στην επεξεργασία των δεδομένων.",
                  "danger")
        elif not request.form.get("truth_declaration"):
            flash("Επιβεβαιώστε ότι τα στοιχεία της αίτησης είναι αληθή.", "danger")
        else:
            try:
                workflow.submit(application, bool(request.form.get("data_retention")))
            except workflow.WorkflowError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("applicant.review", app_id=app_id))
            db.commit()                       # the submission stands even if the check fails
            completeness.run_check(app_id)
            return redirect(url_for("applicant.check", app_id=app_id))
    docs = db.query("SELECT * FROM documents WHERE application_id=? ORDER BY id", [app_id])
    labels = {doc["doc_type"]: doc["label"] for doc in cfg["documents"]}
    return render_template("applicant/review.html", app=application, config=cfg, documents=docs,
                           labels=labels, blockers=blockers, preview=_preview(application, cfg),
                           step=4)


# --- after submission -----------------------------------------------------
@bp.route("/applications/<int:app_id>")
def status(app_id: int):
    application = own_application(app_id)
    if application["status"] == "DRAFT" and not application["protocol_no"]:
        return redirect(url_for("applicant.step1", app_id=app_id))
    history = db.query("SELECT * FROM status_history WHERE application_id=? ORDER BY id DESC", [app_id])
    docs = db.query("SELECT * FROM documents WHERE application_id=? ORDER BY id", [app_id])
    interview = db.query_one("SELECT * FROM interviews WHERE application_id=?", [app_id])
    cfg = programs.get_config(application["program_id"])
    labels = {doc["doc_type"]: doc["label"] for doc in cfg["documents"]}
    return render_template("applicant/status.html", app=application, history=history,
                           documents=docs, interview=interview, labels=labels,
                           result=completeness.load_result(application))


@bp.route("/applications/<int:app_id>/check")
def check(app_id: int):
    application = own_application(app_id)
    result = completeness.load_result(application)
    if result is None:
        return redirect(url_for("applicant.status", app_id=app_id))
    return render_template("applicant/check.html", app=application, result=result)


@bp.route("/applications/<int:app_id>/reopen", methods=["POST"])
def reopen(app_id: int):
    application = own_application(app_id)
    try:
        workflow.reopen(application)
        flash("Η αίτηση άνοιξε για διόρθωση. Υποβάλετέ την ξανά όταν είστε έτοιμοι.", "info")
        return redirect(url_for("applicant.step3", app_id=app_id))
    except workflow.WorkflowError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("applicant.status", app_id=app_id))


@bp.route("/applications/<int:app_id>/interview", methods=["GET", "POST"])
def interview(app_id: int):
    application = own_application(app_id)
    record = db.query_one("SELECT * FROM interviews WHERE application_id=?", [app_id])
    if record is None:
        flash("Δεν έχει ζητηθεί συνέντευξη για αυτή την αίτηση.", "info")
        return redirect(url_for("applicant.status", app_id=app_id))
    if request.method == "POST":
        try:
            slot = interviews.book(application, request.form.get("slot_id", type=int) or 0,
                                   request.form.get("notes", "").strip()[:500])
            flash(f"Η συνέντευξη κλείστηκε για {slot['slot_date'][8:10]}/{slot['slot_date'][5:7]} "
                  f"στις {slot['slot_time']}.", "success")
        except interviews.InterviewError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("applicant.interview", app_id=app_id))
    slots = interviews.available_slots(application["program_id"]) \
        if application["status"] in ("INTERVIEW_REQUIRED", "INTERVIEW_SCHEDULED") else []
    by_day: dict[str, list] = {}
    for slot in slots:
        by_day.setdefault(slot["slot_date"], []).append(slot)
    return render_template("applicant/interview.html", app=application, interview=record,
                           slots_by_day=by_day)


# --- privacy --------------------------------------------------------------
@bp.route("/privacy", endpoint="privacy", methods=["GET", "POST"])
def privacy_page():
    if request.method == "POST":
        try:
            privacy.create_request(g.user, request.form.get("kind", ""),
                                   request.form.get("details", "")[:2000])
            flash("Το αίτημά σας καταχωρίστηκε. Η γραμματεία θα απαντήσει εντός ενός μηνός.", "success")
        except privacy.PrivacyError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("applicant.privacy"))
    requests_ = db.query("SELECT * FROM privacy_requests WHERE user_id=? ORDER BY id DESC",
                         [g.user["id"]])
    log = db.query("SELECT * FROM audit_log WHERE user_id=? ORDER BY id DESC LIMIT 30", [g.user["id"]])
    transfers = db.query(
        "SELECT c.*, d.original_filename FROM ai_calls c LEFT JOIN documents d ON d.id = c.document_id "
        "JOIN applications a ON a.id = c.application_id WHERE a.applicant_id=? ORDER BY c.id DESC "
        "LIMIT 30", [g.user["id"]])
    return render_template("applicant/privacy.html", requests=requests_, log=log, transfers=transfers)



@bp.route("/privacy/export")
def privacy_export():
    data = privacy.export_user_data(g.user)
    audit.record("data_export", g.user["id"], "Λήψη αντιγράφου δεδομένων (JSON).")
    return Response(json.dumps(data, ensure_ascii=False, indent=2),
                    mimetype="application/json; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=ta-dedomena-mou.json"})


@bp.route("/privacy/revoke-consent", methods=["POST"])
def revoke_consent():
    privacy.revoke_consent(g.user)
    flash("Η ανάκληση της συγκατάθεσης καταγράφηκε και η γραμματεία ενημερώθηκε.", "info")
    return redirect(url_for("applicant.privacy"))
