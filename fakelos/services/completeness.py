"""Completeness check of a submitted application.

The check is driven entirely by the configuration of the programme the
applicant chose: mandatory fields, required documents, minimum grade,
and whether document content is verified.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .. import db
from ..constants import ALL_FIELDS
from . import llm, programs, workflow
from .verification import verify_document


def _gr(number: float) -> str:
    """Decimal as written in Greek: 8,7."""
    return f"{number:g}".replace(".", ",")


def _is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def run_check(application_id: int, actor_id: int | None = None) -> dict | None:
    """Check the application, store the report and move it to COMPLETE or
    INCOMPLETE. The application must be in state ``AI_CHECKING``."""
    application = db.query_one("SELECT * FROM applications WHERE id=?", [application_id])
    if application is None:
        return None
    cfg = programs.get_config(application["program_id"])
    documents = db.query("SELECT * FROM documents WHERE application_id=? ORDER BY id", [application_id])
    uploaded = {doc["doc_type"] for doc in documents}

    issues: list[str] = []          # block completeness
    warnings: list[str] = []        # need a human look, do not block
    recommendations: list[str] = []

    # 1. Mandatory fields
    missing_fields = [ALL_FIELDS[name] for name in cfg["required_fields"] if _is_blank(application[name])]
    issues += [f"Λείπει το υποχρεωτικό πεδίο «{label}»." for label in missing_fields]

    # 2. Required documents
    required_types = [doc["doc_type"] for doc in cfg["documents"] if doc["is_required"]]
    missing_docs = []
    for doc_cfg in cfg["documents"]:
        if doc_cfg["doc_type"] in uploaded:
            continue
        if doc_cfg["is_required"]:
            missing_docs.append(doc_cfg["label"])
            issues.append(f"Λείπει το υποχρεωτικό έγγραφο «{doc_cfg['label']}».")
        else:
            recommendations.append(f"Μπορείτε να προσθέσετε το προαιρετικό έγγραφο «{doc_cfg['label']}».")

    # 3. Content of every uploaded document
    by_type = {doc["doc_type"]: doc for doc in cfg["documents"]}
    document_checks = []
    for document in documents:
        doc_cfg = by_type.get(document["doc_type"])
        if not cfg["ai_verify_enabled"] or (doc_cfg is not None and not doc_cfg["ai_verify"]):
            continue
        verdict = verify_document(document["id"])
        if verdict is None:
            continue
        label = doc_cfg["label"] if doc_cfg else programs.document_label(
            application["program_id"], document["doc_type"])
        document_checks.append({
            "doc_id": document["id"], "doc_type": document["doc_type"], "label": label,
            "filename": document["original_filename"], "status": verdict.status,
            "comment": verdict.comment, "confidence": verdict.confidence,
            "extracted": verdict.extracted, "engine": verdict.engine,
        })
        if verdict.status == "mismatch":
            issues.append(f"«{label}»: {verdict.comment}")
        elif verdict.status in ("unreadable", "error"):
            warnings.append(f"«{label}»: {verdict.comment}")

    # 4. Minimum grade of the programme
    gpa = application["gpa"]
    if gpa is not None:
        if not 0 <= gpa <= 10:
            issues.append(f"Ο βαθμός πτυχίου {_gr(gpa)} δεν είναι έγκυρος (κλίμακα 0–10).")
        elif gpa < cfg["min_gpa"]:
            issues.append(f"Ο βαθμός πτυχίου {_gr(gpa)} είναι κάτω από το ελάχιστο όριο "
                          f"{_gr(cfg['min_gpa'])} του προγράμματος.")

    # 5. Graduation year
    year = application["graduation_year"]
    this_year = datetime.now(timezone.utc).year
    if year is not None:
        if year > this_year:
            warnings.append(f"Το έτος αποφοίτησης {year} είναι μελλοντικό.")
        elif year < 1960:
            issues.append(f"Το έτος αποφοίτησης {year} δεν είναι έγκυρο.")

    # 6. Suspiciously small files
    for document in documents:
        if document["file_size"] and document["file_size"] < 1024:
            warnings.append(f"Το αρχείο «{document['original_filename']}» είναι πολύ μικρό "
                            f"({document['file_size']} bytes).")

    # 7. Consent
    if not application["gdpr_consent"]:
        issues.append("Δεν έχει δοθεί συγκατάθεση για την επεξεργασία των δεδομένων.")

    # Share of the checked items that raised no blocking issue
    total = len(cfg["required_fields"]) + len(required_types) + len(document_checks) + 1
    score = round(max(0, total - len(issues)) / total * 100)
    is_complete = not issues

    engine = llm.describe()
    result = {
        "is_complete": is_complete, "score": score,
        "missing_fields": missing_fields, "missing_docs": missing_docs,
        "issues": issues, "warnings": warnings, "recommendations": recommendations,
        "document_checks": document_checks,
        "ai_mode": engine["mode"], "ai_model": engine["model"],
        "checked_at": db.utcnow(),
        "total_docs": len(documents), "required_docs_count": len(required_types),
        "uploaded_required": len(required_types) - len(missing_docs),
    }
    db.execute("UPDATE applications SET ai_check_result=?, ai_check_date=? WHERE id=?",
               [json.dumps(result, ensure_ascii=False), result["checked_at"], application_id])

    if is_complete:
        workflow.change_status(application_id, "COMPLETE",
                               f"Αυτόματος έλεγχος: πλήρης αίτηση (πληρότητα {score}%).", actor_id)
    else:
        workflow.change_status(application_id, "INCOMPLETE",
                               f"Αυτόματος έλεγχος: {len(issues)} "
                               f"{'πρόβλημα' if len(issues) == 1 else 'προβλήματα'} "
                               f"(πληρότητα {score}%).", actor_id)
    return result


def load_result(application) -> dict | None:
    if not application["ai_check_result"]:
        return None
    try:
        return json.loads(application["ai_check_result"])
    except (json.JSONDecodeError, TypeError):
        return None
