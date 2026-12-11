"""Shared fixtures: an application on a temporary database, and helpers
that drive it through the web interface exactly as a browser would."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from fakelos import create_app, db
from fakelos.services import programs

SAMPLES = Path(__file__).resolve().parent.parent / "sample_documents"

# The holder of the sample documents and what the documents state
APPLICANT = {"first_name": "Γιάννης", "last_name": "Παπαδόπουλος", "email": "giannis@example.org",
             "password": "test1234"}
ACADEMIC = {"institution": "Πανεπιστήμιο Πατρών", "degree_title": "Μηχανικών Η/Υ και Πληροφορικής",
            "gpa": "8,7", "graduation_year": "2024", "english_level": "C1"}
VALID_SET = {
    "degree": "01_Ptychio_ΔΕΙΓΜΑ.pdf", "transcript": "02_Analytiki_Vathmologia_ΔΕΙΓΜΑ.pdf",
    "cv": "03_Viografiko_CV_ΔΕΙΓΜΑ.pdf", "motivation": "04_Epistoli_Kinitron_ΔΕΙΓΜΑ.pdf",
    "declaration": "09_Ypefthini_Dilosi_ΔΕΙΓΜΑ.pdf",
}


@pytest.fixture()
def app(tmp_path):
    application = create_app({
        "TESTING": True, "DATABASE": str(tmp_path / "test.db"),
        "UPLOAD_FOLDER": str(tmp_path / "uploads"), "CSRF_ENABLED": False,
        "AI_API_KEY": "", "AI_PROVIDER": "openai", "SECRET_KEY": "test-key", "DEMO_MODE": False,
    })
    (tmp_path / "uploads").mkdir(exist_ok=True)
    with application.app_context():
        db.ensure_schema()
        for email, first, last, role in [("admin@test.gr", "Ελένη", "Γραμματέα", "admin"),
                                         ("eval@test.gr", "Νίκος", "Αξιολογητής", "evaluator"),
                                         ("eval2@test.gr", "Μαρία", "Κριτή", "evaluator")]:
            db.execute("INSERT INTO users (email, password_hash, first_name, last_name, role) "
                       "VALUES (?,?,?,?,?)",
                       [email, generate_password_hash("staff1234", method="pbkdf2:sha256:1000"),
                        first, last, role])
        program_id = programs.create_program("ΠΜΣ Δοκιμών", "Πρόγραμμα για τους ελέγχους", 2,
                                             None, 6.5, requires_interview=False)
        db.commit()
        application.config["TEST_PROGRAM_ID"] = program_id
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def program_id(app) -> int:
    return app.config["TEST_PROGRAM_ID"]


def query(app, sql, params=()):
    with app.app_context():
        return [dict(row) for row in db.query(sql, params)]


def login(client, email, password="staff1234"):
    return client.post("/login", data={"email": email, "password": password})


def logout(client):
    return client.post("/logout")


def register(client, **overrides):
    data = {**APPLICANT, "password_confirm": APPLICANT["password"], "gdpr_consent": "1", **overrides}
    if "password" in overrides and "password_confirm" not in overrides:
        data["password_confirm"] = overrides["password"]
    return client.post("/register", data=data)


def sample(name: str) -> bytes:
    return (SAMPLES / name).read_bytes()


def upload(client, app_id: int, doc_type: str, filename: str, data: bytes | None = None):
    payload = data if data is not None else sample(filename)
    return client.post(f"/applicant/applications/{app_id}/step/3",
                       data={"doc_type": doc_type, "file": (io.BytesIO(payload), filename)},
                       content_type="multipart/form-data")


def fill_application(client, program_id: int, documents: dict | None = None, **academic) -> int:
    """Register-less helper: the client must be logged in as an applicant."""
    response = client.post("/applicant/applications/new", data={"program_id": program_id})
    app_id = int(response.headers["Location"].rstrip("/").split("/")[-3])
    assert client.post(f"/applicant/applications/{app_id}/step/1",
                       data={"program_id": program_id, "phone": "6912345678"}).status_code == 302
    assert client.post(f"/applicant/applications/{app_id}/step/2",
                       data={**ACADEMIC, **academic}).status_code == 302
    for doc_type, filename in (VALID_SET if documents is None else documents).items():
        assert upload(client, app_id, doc_type, filename).status_code == 302
    return app_id


def submit(client, app_id: int):
    return client.post(f"/applicant/applications/{app_id}/review",
                       data={"gdpr_consent": "1", "truth_declaration": "1"})


def status_of(app, app_id: int) -> str:
    return query(app, "SELECT status FROM applications WHERE id=?", [app_id])[0]["status"]


@pytest.fixture()
def applicant(client):
    """A registered and logged-in applicant."""
    assert register(client).status_code == 302
    return client


@pytest.fixture()
def complete_application(app, applicant, program_id) -> int:
    app_id = fill_application(applicant, program_id)
    submit(applicant, app_id)
    assert status_of(app, app_id) == "COMPLETE"
    return app_id
