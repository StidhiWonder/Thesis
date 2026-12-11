"""Per-programme requirements are data, edited by the administrator."""
from conftest import fill_application, login, logout, query, status_of, submit, upload


def as_admin(client):
    logout(client)
    login(client, "admin@test.gr")


def as_applicant(client):
    logout(client)
    login(client, "giannis@example.org", "test1234")


def test_new_programme_starts_with_default_documents(app, client):
    login(client, "admin@test.gr")
    client.post("/admin/programs", data={"name": "ΠΜΣ Νέο", "max_positions": "20", "min_gpa": "7"})
    program = query(app, "SELECT * FROM programs WHERE name='ΠΜΣ Νέο'")[0]
    types = [d["doc_type"] for d in query(app, "SELECT doc_type FROM program_documents WHERE program_id=?",
                                          [program["id"]])]
    assert {"degree", "transcript", "cv", "motivation", "declaration"} <= set(types)


def test_document_added_by_admin_becomes_required_without_code(app, applicant, program_id):
    as_admin(applicant)
    applicant.post(f"/admin/programs/{program_id}/documents",
                   data={"label": "Βεβαίωση προϋπηρεσίας", "doc_type": "Work Proof", "is_required": "1",
                         "ai_verify": "1", "verify_identity": "1",
                         "expected_content": "Βεβαίωση εργοδότη για την προϋπηρεσία."})
    assert query(app, "SELECT doc_type FROM program_documents WHERE label LIKE 'Βεβαίωση προ%'")[0][
               "doc_type"] == "work_proof"

    as_applicant(applicant)
    app_id = fill_application(applicant, program_id)
    assert "Βεβαίωση προϋπηρεσίας" in applicant.get(
        f"/applicant/applications/{app_id}/step/3").get_data(as_text=True)
    submit(applicant, app_id)
    assert status_of(app, app_id) == "INCOMPLETE"

    applicant.post(f"/applicant/applications/{app_id}/reopen")
    upload(applicant, app_id, "work_proof", "08_Vevaiosi_Proypiresias_ΔΕΙΓΜΑ.pdf")
    submit(applicant, app_id)
    assert status_of(app, app_id) == "COMPLETE"


def test_custom_document_type_is_checked_against_its_own_label(app, applicant, program_id):
    as_admin(applicant)
    applicant.post(f"/admin/programs/{program_id}/documents",
                   data={"label": "Βεβαίωση προϋπηρεσίας", "doc_type": "work_proof", "is_required": "1",
                         "ai_verify": "1", "verify_identity": "1"})
    as_applicant(applicant)
    app_id = fill_application(applicant, program_id)
    upload(applicant, app_id, "work_proof", "04_Epistoli_Kinitron_ΔΕΙΓΜΑ.pdf")   # wrong document
    submit(applicant, app_id)
    verdict = query(app, "SELECT ai_status FROM documents WHERE doc_type='work_proof'")[0]
    assert verdict["ai_status"] == "mismatch" and status_of(app, app_id) == "INCOMPLETE"


def test_minimum_grade_and_required_fields_come_from_the_programme(app, applicant, program_id):
    as_admin(applicant)
    applicant.post(f"/admin/programs/{program_id}/parameters",
                   data={"name": "ΠΜΣ Δοκιμών", "max_positions": "5", "min_gpa": "9", "is_active": "1",
                         "requires_tertiary": "1", "ai_verify_enabled": "1",
                         "required_fields": ["phone", "nationality"]})
    as_applicant(applicant)
    app_id = fill_application(applicant, program_id)
    submit(applicant, app_id)
    page = applicant.get(f"/applicant/applications/{app_id}/check").get_data(as_text=True)
    assert status_of(app, app_id) == "INCOMPLETE"
    assert "κάτω από το ελάχιστο όριο 9 " in page and "Υπηκοότητα" in page


def test_optional_document_and_disabled_content_check(app, applicant, program_id):
    as_admin(applicant)
    row = query(app, "SELECT id FROM program_documents WHERE doc_type='declaration'")[0]
    applicant.post(f"/admin/programs/{program_id}/documents/{row['id']}",
                   data={"action": "save", "label": "Υπεύθυνη δήλωση"})          # all switches off
    as_applicant(applicant)
    docs = {"degree": "01_Ptychio_ΔΕΙΓΜΑ.pdf", "transcript": "02_Analytiki_Vathmologia_ΔΕΙΓΜΑ.pdf",
            "cv": "03_Viografiko_CV_ΔΕΙΓΜΑ.pdf", "motivation": "04_Epistoli_Kinitron_ΔΕΙΓΜΑ.pdf"}
    app_id = fill_application(applicant, program_id, documents=docs)
    submit(applicant, app_id)
    assert status_of(app, app_id) == "COMPLETE"


def test_vocational_certificate_accepted_when_programme_does_not_require_university_degree(
        app, applicant, program_id):
    as_admin(applicant)
    applicant.post(f"/admin/programs/{program_id}/parameters",
                   data={"name": "ΠΜΣ Δοκιμών", "max_positions": "5", "min_gpa": "5", "is_active": "1",
                         "ai_verify_enabled": "1", "required_fields": ["phone"]})   # requires_tertiary off
    as_applicant(applicant)
    app_id = fill_application(applicant, program_id, documents={})
    upload(applicant, app_id, "degree", "11_ΛΑΘΟΣ_Pistopoiitiko_IEK.pdf")
    submit(applicant, app_id)
    comment = query(app, "SELECT ai_comment FROM documents WHERE doc_type='degree'")[0]["ai_comment"]
    assert "ΙΕΚ" not in comment or "Μη αποδεκτός τίτλος" not in comment


def test_admin_overrides_an_automatic_verdict(app, applicant, program_id):
    app_id = fill_application(applicant, program_id, documents={"cv": "00_ΛΑΘΟΣ_Logariasmos_Revmatos.pdf"})
    submit(applicant, app_id)
    document = query(app, "SELECT * FROM documents")[0]
    assert document["ai_status"] == "mismatch"
    as_admin(applicant)
    applicant.post(f"/admin/documents/{document['id']}/verdict", data={"verdict": "valid"})
    document = query(app, "SELECT * FROM documents")[0]
    assert document["ai_status"] == "valid" and document["ai_engine"] == "manual"
