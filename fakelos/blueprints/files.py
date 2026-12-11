"""Authorised access to uploaded documents.

Files never have a public URL. An applicant reaches only their own files;
staff reach files of submitted applications, and every such access is
written to the accountability log.
"""
from __future__ import annotations

import os

from flask import Blueprint, abort, g, send_file

from .. import db, security
from ..constants import STAFF_VISIBLE_STATUSES
from ..services import audit, documents

bp = Blueprint("files", __name__, url_prefix="/files")


@bp.route("/<int:doc_id>")
@security.login_required
def download(doc_id: int):
    document = db.query_one(
        "SELECT d.*, a.applicant_id, a.status, a.protocol_no FROM documents d "
        "JOIN applications a ON a.id = d.application_id WHERE d.id=?", [doc_id])
    if document is None:
        abort(404)
    is_owner = document["applicant_id"] == g.user["id"]
    is_staff = g.user["role"] in ("admin", "evaluator") and document["status"] in STAFF_VISIBLE_STATUSES
    if not (is_owner or is_staff):
        abort(404)                       # do not reveal that the file exists
    path = documents.path_for(document["stored_filename"])
    if not os.path.isfile(path):
        abort(404)
    if not is_owner:
        audit.record("document_viewed", document["applicant_id"],
                     f"{document['original_filename']} (αίτηση {document['protocol_no']})")
    extension = document["stored_filename"].rsplit(".", 1)[-1]
    inline = extension in ("pdf", "png", "jpg", "jpeg")
    response = send_file(path, as_attachment=not inline,
                         download_name=document["original_filename"], max_age=0)
    response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; " \
                                                  "img-src 'self' data:; object-src 'self'; frame-ancestors 'none'"
    return response
