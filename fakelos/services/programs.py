"""Per-programme configuration: which fields and documents a programme
asks for and how its applications are checked. Everything here is data
edited by the administrator, not code."""
from __future__ import annotations

import json
import re

from .. import db
from ..constants import (ALL_FIELDS, DEFAULT_PROGRAM_DOCS,
                         DEFAULT_REQUIRED_FIELDS, DOC_TYPE_LABELS)


def required_fields(program) -> list[str]:
    if program is None or not program["required_fields"]:
        return list(DEFAULT_REQUIRED_FIELDS)
    try:
        fields = json.loads(program["required_fields"])
    except (json.JSONDecodeError, TypeError):
        return list(DEFAULT_REQUIRED_FIELDS)
    return [name for name in fields if name in ALL_FIELDS]


def get_config(program_id: int | None) -> dict:
    """Requirements of a programme; defaults apply while none is chosen."""
    program = db.query_one("SELECT * FROM programs WHERE id=?", [program_id]) if program_id else None
    documents = [dict(row) for row in db.query(
        "SELECT * FROM program_documents WHERE program_id=? ORDER BY sort_order, id", [program_id])
    ] if program else []
    if program is None:
        documents = [{"doc_type": code, "label": label, "is_required": required, "ai_verify": verify,
                      "verify_identity": identity, "expected_content": expected}
                     for code, label, required, verify, identity, expected in DEFAULT_PROGRAM_DOCS]
    return {
        "program": program,
        "documents": documents,
        "required_fields": required_fields(program),
        "min_gpa": program["min_gpa"] if program else 5.0,
        "requires_interview": bool(program["requires_interview"]) if program else False,
        "requires_tertiary": bool(program["requires_tertiary"]) if program else True,
        "ai_verify_enabled": bool(program["ai_verify_enabled"]) if program else True,
    }


def create_program(name: str, description: str, max_positions: int, deadline: str | None,
                   min_gpa: float, requires_interview: bool = False) -> int:
    """Create a programme that starts with the default document list."""
    program_id = db.execute(
        "INSERT INTO programs (name, description, max_positions, deadline, min_gpa, "
        "requires_interview, required_fields, created_at) VALUES (?,?,?,?,?,?,?,?)",
        [name, description, max_positions, deadline, min_gpa, 1 if requires_interview else 0,
         json.dumps(DEFAULT_REQUIRED_FIELDS), db.utcnow()]).lastrowid
    for order, (code, label, required, verify, identity, expected) in enumerate(DEFAULT_PROGRAM_DOCS):
        add_document(program_id, code, label, bool(required), bool(verify), bool(identity),
                     expected, order)
    return program_id


def add_document(program_id: int, doc_type: str, label: str, is_required: bool, ai_verify: bool,
                 verify_identity: bool, expected_content: str | None, sort_order: int | None = None) -> int:
    if sort_order is None:
        sort_order = (db.scalar("SELECT COALESCE(MAX(sort_order), 0) FROM program_documents "
                                "WHERE program_id=?", [program_id]) or 0) + 1
    return db.execute(
        "INSERT INTO program_documents (program_id, doc_type, label, is_required, ai_verify, "
        "verify_identity, expected_content, sort_order, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        [program_id, doc_type, label, int(is_required), int(ai_verify), int(verify_identity),
         expected_content or None, sort_order, db.utcnow()]).lastrowid


def slugify_doc_type(text: str) -> str:
    """Turn a free-text code into a safe identifier (``work_proof``)."""
    slug = re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")
    return slug[:40]


def document_label(program_id: int | None, doc_type: str) -> str:
    """Label of a document type, preferring the programme's own wording."""
    row = db.query_one("SELECT label FROM program_documents WHERE program_id=? AND doc_type=?",
                       [program_id, doc_type]) if program_id else None
    if row is None:
        row = db.query_one("SELECT label FROM program_documents WHERE doc_type=? LIMIT 1", [doc_type])
    return row["label"] if row else DOC_TYPE_LABELS.get(doc_type, doc_type)


def is_open(program) -> bool:
    """A programme accepts submissions while active and before its deadline."""
    if program is None or not program["is_active"]:
        return False
    return not program["deadline"] or program["deadline"] >= db.utcnow()[:10]
