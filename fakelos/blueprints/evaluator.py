"""Evaluator area: the queue of dossiers and the scoring page."""
from __future__ import annotations

from flask import (Blueprint, abort, flash, g, redirect, render_template,
                   request, url_for)

from .. import db, security
from ..constants import EVALUABLE_STATUSES, STAFF_VISIBLE_STATUSES
from ..services import completeness, evaluations, programs, workflow

bp = Blueprint("evaluator", __name__, url_prefix="/evaluator")


@bp.before_request
@security.role_required("evaluator")
def _evaluators_only():
    """Every view of this blueprint requires the evaluator role."""


@bp.route("/")
def dashboard():
    view = request.args.get("view", "pending")
    marks = ",".join("?" * len(EVALUABLE_STATUSES))
    rows = db.query(
        "SELECT a.id, a.protocol_no, a.status, a.gpa, a.institution, a.degree_title, a.submitted_at, "
        "u.first_name, u.last_name, p.name AS program_name, "
        "e.average_score AS my_score, e.is_submitted AS my_submitted, "
        "(SELECT COUNT(*) FROM evaluations x WHERE x.application_id = a.id AND x.is_submitted=1) "
        "AS evaluation_count "
        "FROM applications a JOIN users u ON u.id = a.applicant_id "
        "LEFT JOIN programs p ON p.id = a.program_id "
        "LEFT JOIN evaluations e ON e.application_id = a.id AND e.evaluator_id = ? "
        f"WHERE a.status IN ({marks}) OR (e.is_submitted = 1) "
        "ORDER BY a.submitted_at", [g.user["id"], *EVALUABLE_STATUSES])
    pending = [row for row in rows if not row["my_submitted"] and row["status"] in EVALUABLE_STATUSES]
    done = [row for row in rows if row["my_submitted"]]
    return render_template("evaluator/dashboard.html", view=view, pending=pending, done=done,
                           rows=done if view == "done" else pending)


@bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
def review(app_id: int):
    application = workflow.get(app_id)
    if application is None or application["status"] not in STAFF_VISIBLE_STATUSES:
        abort(404)
    own = evaluations.get_own(app_id, g.user["id"])
    can_score = application["status"] in EVALUABLE_STATUSES
    if not can_score and own is None:
        abort(404)                    # not (yet) a dossier for evaluators
    if request.method == "POST":
        try:
            scores = evaluations.parse_scores(request.form)
            average = evaluations.submit(application, g.user, scores,
                                         request.form.get("comments", "").strip()[:4000],
                                         bool(request.form.get("flagged")))
            flash(f"Η αξιολόγηση καταχωρίστηκε με μέσο όρο {str(average).replace('.', ',')}.",
                  "success")
            return redirect(url_for("evaluator.dashboard"))
        except evaluations.EvaluationError as exc:
            flash(str(exc), "danger")
    elif can_score:
        evaluations.mark_opened(application, g.user)
        application = workflow.get(app_id)
    docs = db.query("SELECT * FROM documents WHERE application_id=? ORDER BY id", [app_id])
    cfg = programs.get_config(application["program_id"])
    labels = {doc["doc_type"]: doc["label"] for doc in cfg["documents"]}
    return render_template("evaluator/review.html", app=application, documents=docs, labels=labels,
                           own=own, can_score=can_score, criteria=evaluations.CRITERIA,
                           form=request.form if request.method == "POST" else None,
                           result=completeness.load_result(application),
                           others=evaluations.summary(app_id))
