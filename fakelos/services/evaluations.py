"""Scoring of applications by evaluators."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .. import db
from ..constants import EVALUABLE_STATUSES
from . import interviews, workflow

CRITERIA = [
    ("score_academic", "Ακαδημαϊκό υπόβαθρο"),
    ("score_research", "Ερευνητική και επαγγελματική εμπειρία"),
    ("score_motivation", "Κίνητρα και στόχοι"),
    ("score_recommendations", "Συστατικές επιστολές"),
]


class EvaluationError(ValueError):
    pass


def get_own(application_id: int, evaluator_id: int):
    return db.query_one("SELECT * FROM evaluations WHERE application_id=? AND evaluator_id=?",
                        [application_id, evaluator_id])


def mark_opened(application, evaluator) -> None:
    """The first evaluator to open a complete dossier starts its evaluation."""
    if application["status"] == "COMPLETE":
        workflow.change_status(
            application["id"], "UNDER_EVALUATION",
            f"Άνοιγμα φακέλου από {evaluator['first_name']} {evaluator['last_name']}.",
            evaluator["id"])


def parse_scores(form) -> dict[str, float]:
    scores = {}
    for field, label in CRITERIA:
        raw = (form.get(field) or "").strip().replace(",", ".")
        try:
            value = float(raw)
        except ValueError:
            raise EvaluationError(f"Συμπληρώστε βαθμό από 0 έως 10 για το κριτήριο «{label}».") from None
        if not 0 <= value <= 10:
            raise EvaluationError(f"Ο βαθμός για το κριτήριο «{label}» πρέπει να είναι από 0 έως 10.")
        scores[field] = round(value, 1)
    return scores


def submit(application, evaluator, scores: dict[str, float], comments: str, flagged: bool) -> float:
    """Store (or update) the evaluator's scores and advance the workflow."""
    if application["status"] not in EVALUABLE_STATUSES:
        raise EvaluationError("Η αίτηση δεν βρίσκεται σε στάδιο αξιολόγησης.")
    # Half-up rounding in decimal arithmetic, so that the stored mean is the
    # one a person would compute by hand (8,125 -> 8,13).
    mean = sum(Decimal(str(value)) for value in scores.values()) / len(scores)
    average = float(mean.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    now = db.utcnow()
    db.execute(
        "INSERT INTO evaluations (application_id, evaluator_id, score_academic, score_research, "
        "score_motivation, score_recommendations, average_score, comments, flagged_for_discussion, "
        "is_submitted, created_at, submitted_at) VALUES (?,?,?,?,?,?,?,?,?,1,?,?) "
        "ON CONFLICT (application_id, evaluator_id) DO UPDATE SET "
        "score_academic=excluded.score_academic, score_research=excluded.score_research, "
        "score_motivation=excluded.score_motivation, "
        "score_recommendations=excluded.score_recommendations, average_score=excluded.average_score, "
        "comments=excluded.comments, flagged_for_discussion=excluded.flagged_for_discussion, "
        "is_submitted=1, submitted_at=excluded.submitted_at",
        [application["id"], evaluator["id"], scores["score_academic"], scores["score_research"],
         scores["score_motivation"], scores["score_recommendations"], average, comments,
         int(flagged), now, now])

    name = f"{evaluator['first_name']} {evaluator['last_name']}"
    if application["status"] == "COMPLETE":
        workflow.change_status(application["id"], "UNDER_EVALUATION",
                               f"Άνοιγμα φακέλου από {name}.", evaluator["id"])
    if application["status"] in ("COMPLETE", "UNDER_EVALUATION"):
        workflow.change_status(application["id"], "EVALUATED",
                               f"Αξιολόγηση από {name}, μέσος όρος {str(average).replace('.', ',')}.", evaluator["id"])
        if application["program_requires_interview"]:
            interviews.require(application["id"], None,
                               "Το πρόγραμμα προβλέπει συνέντευξη μετά την αξιολόγηση.")
    return average


def summary(application_id: int) -> dict:
    """Submitted evaluations of an application and their overall mean."""
    rows = db.query(
        "SELECT e.*, u.first_name, u.last_name FROM evaluations e JOIN users u ON u.id = e.evaluator_id "
        "WHERE e.application_id=? AND e.is_submitted=1 ORDER BY e.submitted_at", [application_id])
    averages = [row["average_score"] for row in rows if row["average_score"] is not None]
    return {"rows": rows, "count": len(rows),
            "mean": round(sum(averages) / len(averages), 2) if averages else None,
            "flagged": any(row["flagged_for_discussion"] for row in rows)}
