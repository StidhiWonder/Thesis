"""Data-subject rights and storage limitation."""
import json
import os

from conftest import login, logout, query, status_of
from fakelos import db
from fakelos.services import privacy


def test_export_contains_the_subjects_data_and_is_logged(app, complete_application, applicant):
    response = applicant.get("/applicant/privacy/export")
    data = json.loads(response.get_data(as_text=True))
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert data["account"]["email"] == "giannis@example.org"
    assert "password_hash" not in json.dumps(data)
    assert len(data["applications"][0]["documents"]) == 5
    assert "data_export" in [row["action"] for row in query(app, "SELECT action FROM audit_log")]


def test_only_one_open_request_per_kind(app, applicant):
    for _ in range(2):
        applicant.post("/applicant/privacy", data={"kind": "deletion", "details": ""})
    applicant.post("/applicant/privacy", data={"kind": "correction", "details": ""})   # needs details
    assert len(query(app, "SELECT id FROM privacy_requests")) == 1


def test_approved_deletion_erases_files_and_personal_fields(app, complete_application, applicant):
    applicant.post("/applicant/privacy", data={"kind": "deletion", "details": "Αποσύρω την αίτηση."})
    logout(applicant)
    login(applicant, "admin@test.gr")
    request_id = query(app, "SELECT id FROM privacy_requests")[0]["id"]
    applicant.post(f"/admin/privacy/requests/{request_id}", data={"decision": "approve"})

    user = query(app, "SELECT * FROM users WHERE role='applicant'")[0]
    assert user["is_active"] == 0 and user["email"].endswith("@invalid") and user["last_name"] == "—"
    application = query(app, "SELECT * FROM applications")[0]
    assert application["institution"] is None and application["phone"] is None
    assert application["ai_check_result"] is None and application["status"] == "REJECTED"
    assert query(app, "SELECT COUNT(*) AS c FROM documents")[0]["c"] == 0
    assert os.listdir(app.config["UPLOAD_FOLDER"]) == []
    assert "data_erased" in [row["action"] for row in query(app, "SELECT action FROM audit_log")]
    logout(applicant)
    assert login(applicant, "giannis@example.org", "test1234").status_code == 401


def test_rejecting_a_request_needs_a_reason(app, applicant):
    applicant.post("/applicant/privacy", data={"kind": "deletion", "details": ""})
    logout(applicant)
    login(applicant, "admin@test.gr")
    request_id = query(app, "SELECT id FROM privacy_requests")[0]["id"]
    applicant.post(f"/admin/privacy/requests/{request_id}", data={"decision": "reject", "reason": ""})
    assert query(app, "SELECT status FROM privacy_requests")[0]["status"] == "pending"
    applicant.post(f"/admin/privacy/requests/{request_id}",
                   data={"decision": "reject", "reason": "Εκκρεμεί νομική υποχρέωση διατήρησης."})
    assert query(app, "SELECT status FROM privacy_requests")[0]["status"] == "rejected"


def test_expired_dossiers_are_purged_unless_retention_was_allowed(app, complete_application):
    with app.test_request_context():
        db.execute("UPDATE applications SET status='REJECTED', updated_at='2020-01-01T00:00:00'")
        db.execute("UPDATE applications SET data_retention_consent=1")
        assert privacy.purge_expired(12) == 0
        db.execute("UPDATE applications SET data_retention_consent=0")
        assert privacy.purge_expired(12) == 1
        assert privacy.purge_expired(12) == 0                 # idempotent
        db.commit()
    assert query(app, "SELECT institution FROM applications")[0]["institution"] is None
    assert query(app, "SELECT COUNT(*) AS c FROM documents")[0]["c"] == 0
    assert status_of(app, complete_application) == "REJECTED"


def test_withdrawal_of_consent_is_recorded_and_reported(app, applicant):
    applicant.post("/applicant/privacy/revoke-consent")
    assert query(app, "SELECT gdpr_consent FROM users WHERE role='applicant'")[0]["gdpr_consent"] == 0
    assert query(app, "SELECT COUNT(*) AS c FROM notifications n JOIN users u ON u.id=n.user_id "
                      "WHERE u.role='admin'")[0]["c"] == 1
