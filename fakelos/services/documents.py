"""Storage of uploaded files.

Files are kept outside the web root under random names; they are only
ever served through the authorised download view (``blueprints.files``).
"""
from __future__ import annotations

import hashlib
import os
import secrets

from flask import current_app

from .. import db
from ..constants import FILE_SIGNATURES


class UploadError(ValueError):
    """The uploaded file was refused; the message is shown to the user."""


def path_for(stored_filename: str) -> str:
    return os.path.join(current_app.config["UPLOAD_FOLDER"], stored_filename)


def _extension(filename: str) -> str:
    return filename.rsplit(".", 1)[1].lower() if "." in filename else ""


def validate(file_storage) -> tuple[str, bytes]:
    """Check name, type and content of an upload; return ``(extension, data)``."""
    if file_storage is None or not file_storage.filename:
        raise UploadError("Επιλέξτε αρχείο.")
    extension = _extension(file_storage.filename)
    if extension not in current_app.config["ALLOWED_EXTENSIONS"]:
        raise UploadError("Αυτός ο τύπος αρχείου δεν γίνεται δεκτός. Ανεβάστε PDF, DOCX, JPG ή PNG.")
    data = file_storage.read()
    if not data:
        raise UploadError("Το αρχείο είναι κενό.")
    if not any(data.startswith(signature) for signature in FILE_SIGNATURES[extension]):
        raise UploadError("Το περιεχόμενο του αρχείου δεν αντιστοιχεί στην κατάληξή του.")
    return extension, data


def display_name(filename: str) -> str:
    """The user's own file name, made safe for display.

    It is never used as a path (files are stored under random names), so
    Greek letters are kept; only directories and control characters go.
    """
    name = os.path.basename(filename.replace("\\", "/"))
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[-150:]


def save(application_id: int, doc_type: str, file_storage) -> int:
    """Store an upload, replacing an earlier file of the same type."""
    extension, data = validate(file_storage)
    original = display_name(file_storage.filename) or f"{doc_type}.{extension}"
    stored = f"{application_id}_{secrets.token_hex(16)}.{extension}"
    with open(path_for(stored), "wb") as handle:
        handle.write(data)

    for previous in db.query("SELECT * FROM documents WHERE application_id=? AND doc_type=?",
                             [application_id, doc_type]):
        delete(previous)
    return db.execute(
        "INSERT INTO documents (application_id, doc_type, original_filename, stored_filename, "
        "file_size, mime_type, sha256, uploaded_at) VALUES (?,?,?,?,?,?,?,?)",
        [application_id, doc_type, original, stored, len(data), file_storage.mimetype,
         hashlib.sha256(data).hexdigest(), db.utcnow()]).lastrowid


def delete(document) -> None:
    """Remove a document row together with its file."""
    try:
        os.remove(path_for(document["stored_filename"]))
    except OSError:
        pass
    db.execute("DELETE FROM documents WHERE id=?", [document["id"]])


def delete_all(application_id: int) -> int:
    documents = db.query("SELECT * FROM documents WHERE application_id=?", [application_id])
    for document in documents:
        delete(document)
    return len(documents)
