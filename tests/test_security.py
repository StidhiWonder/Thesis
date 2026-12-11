import io

from conftest import (fill_application, login, logout, query, register, sample,
                      status_of, submit, upload)
from fakelos import create_app


def test_state_changing_requests_need_a_csrf_token(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db"),
                      "UPLOAD_FOLDER": str(tmp_path), "SECRET_KEY": "k"})
    client = app.test_client()
    assert client.post("/login", data={"email": "a@b.gr", "password": "x"}).status_code == 400
    page = client.get("/login").get_data(as_text=True)
    token = page.split('name="csrf_token" value="')[1].split('"')[0]
    assert client.post("/login", data={"email": "a@b.gr", "password": "x",
                                       "csrf_token": token}).status_code == 401


def test_security_headers_are_set(client):
    headers = client.get("/login").headers
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"


def test_pages_with_personal_data_are_not_cached(applicant):
    assert applicant.get("/applicant/").headers["Cache-Control"] == "no-store"


def test_applicant_cannot_open_another_applicants_application_or_file(app, applicant, program_id):
    app_id = fill_application(applicant, program_id)
    doc_id = query(app, "SELECT id FROM documents WHERE application_id=?", [app_id])[0]["id"]
    logout(applicant)
    register(applicant, email="other@example.org", first_name="Άλλος", last_name="Χρήστης")
    for url in (f"/applicant/applications/{app_id}", f"/applicant/applications/{app_id}/step/1",
                f"/applicant/applications/{app_id}/check", f"/files/{doc_id}"):
        assert applicant.get(url).status_code == 404, url
    assert applicant.post(f"/applicant/applications/{app_id}/delete").status_code == 404


def test_staff_cannot_open_files_of_an_unsubmitted_draft(app, applicant, program_id):
    app_id = fill_application(applicant, program_id)
    doc_id = query(app, "SELECT id FROM documents WHERE application_id=?", [app_id])[0]["id"]
    logout(applicant)
    login(applicant, "admin@test.gr")
    assert applicant.get(f"/files/{doc_id}").status_code == 404
    assert applicant.get(f"/admin/applications/{app_id}").status_code == 404


def test_staff_access_to_a_file_is_logged(app, complete_application, applicant):
    doc_id = query(app, "SELECT id FROM documents WHERE application_id=?", [complete_application])[0]["id"]
    assert applicant.get(f"/files/{doc_id}").status_code == 200       # owner: not logged
    logout(applicant)
    login(applicant, "eval@test.gr")
    assert applicant.get(f"/files/{doc_id}").status_code == 200
    assert [row["action"] for row in query(app, "SELECT action FROM audit_log")].count("document_viewed") == 1


def test_upload_rejects_wrong_type_disguised_content_and_empty_file(app, applicant, program_id):
    app_id = fill_application(applicant, program_id, documents={})
    upload(applicant, app_id, "cv", "malware.exe", b"MZ" + b"\0" * 64)
    upload(applicant, app_id, "cv", "cv.pdf", b"<html><script>alert(1)</script></html>")
    upload(applicant, app_id, "cv", "cv.pdf", b"")
    assert query(app, "SELECT COUNT(*) AS c FROM documents")[0]["c"] == 0


def test_upload_rejects_document_type_the_programme_does_not_ask_for(applicant, program_id):
    app_id = fill_application(applicant, program_id, documents={})
    assert upload(applicant, app_id, "passport", "x.pdf", sample("03_Viografiko_CV_ΔΕΙΓΜΑ.pdf")).status_code == 400


def test_file_is_stored_under_a_random_name_and_replaced_on_reupload(app, applicant, program_id):
    app_id = fill_application(applicant, program_id, documents={})
    upload(applicant, app_id, "cv", "../../etc/passwd.pdf", sample("03_Viografiko_CV_ΔΕΙΓΜΑ.pdf"))
    upload(applicant, app_id, "cv", "βιογραφικό.pdf", sample("03_Viografiko_CV_ΔΕΙΓΜΑ.pdf"))
    rows = query(app, "SELECT * FROM documents")
    assert len(rows) == 1 and rows[0]["original_filename"] == "βιογραφικό.pdf"
    assert "/" not in rows[0]["stored_filename"] and "passwd" not in rows[0]["stored_filename"]
    import os
    assert os.listdir(app.config["UPLOAD_FOLDER"]) == [rows[0]["stored_filename"]]


def test_oversized_upload_is_refused(app, applicant, program_id):
    app_id = fill_application(applicant, program_id, documents={})
    big = b"%PDF-1.4\n" + b"0" * (app.config["MAX_CONTENT_LENGTH"] + 10)
    response = applicant.post(f"/applicant/applications/{app_id}/step/3",
                              data={"doc_type": "cv", "file": (io.BytesIO(big), "big.pdf")},
                              content_type="multipart/form-data")
    assert response.status_code == 413


def test_submitted_application_cannot_be_edited(app, complete_application, applicant):
    response = applicant.post(f"/applicant/applications/{complete_application}/step/2",
                              data={"gpa": "10"})
    assert response.status_code == 302
    assert query(app, "SELECT gpa FROM applications")[0]["gpa"] == 8.7
    assert status_of(app, complete_application) == "COMPLETE"


def test_user_text_is_escaped_in_pages(app, client, program_id):
    register(client, first_name="<script>alert(1)</script>", last_name="Παπαδόπουλος")
    app_id = fill_application(client, program_id)
    submit(client, app_id)
    logout(client)
    login(client, "admin@test.gr")
    page = client.get(f"/admin/applications/{app_id}").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_csv_export_neutralises_formula_cells(app, client, program_id):
    register(client, first_name="=HYPERLINK(1)", last_name="Παπαδόπουλος")
    submit(client, fill_application(client, program_id))
    logout(client)
    login(client, "admin@test.gr")
    body = client.get("/admin/applications/export.csv").get_data(as_text=True)
    assert "'=HYPERLINK(1)" in body
