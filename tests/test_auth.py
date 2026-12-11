from conftest import APPLICANT, login, logout, query, register


def test_anonymous_user_is_sent_to_login(client):
    response = client.get("/applicant/")
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_register_logs_in_and_records_consent(app, client):
    assert register(client).headers["Location"].endswith("/applicant/")
    user = query(app, "SELECT * FROM users WHERE email=?", [APPLICANT["email"]])[0]
    assert user["role"] == "applicant" and user["gdpr_consent"] == 1
    assert not user["password_hash"].startswith(APPLICANT["password"])
    assert query(app, "SELECT action FROM audit_log WHERE user_id=?", [user["id"]])[0]["action"] == "consent_given"


def test_register_rejects_weak_password_and_missing_consent(app, client):
    assert register(client, password="12345678").status_code == 400
    assert register(client, password="short1").status_code == 400
    assert register(client, gdpr_consent="").status_code == 400
    assert query(app, "SELECT COUNT(*) AS c FROM users WHERE role='applicant'")[0]["c"] == 0


def test_register_refuses_duplicate_email(client):
    register(client)
    logout(client)
    assert register(client, email=APPLICANT["email"].upper()).status_code == 400


def test_registration_never_grants_a_staff_role(app, client):
    register(client, role="admin")
    assert query(app, "SELECT role FROM users WHERE email=?", [APPLICANT["email"]])[0]["role"] == "applicant"


def test_login_wrong_password(client):
    assert login(client, "admin@test.gr", "wrong-password").status_code == 401


def test_login_is_locked_after_repeated_failures(client):
    for _ in range(5):
        login(client, "admin@test.gr", "wrong-password")
    assert login(client, "admin@test.gr", "staff1234").status_code == 429


def test_each_role_reaches_only_its_own_area(client):
    login(client, "eval@test.gr")
    assert client.get("/evaluator/").status_code == 200
    assert client.get("/admin/").status_code == 403
    assert client.get("/applicant/").status_code == 403


def test_deactivated_account_cannot_log_in_and_loses_its_session(app, client):
    login(client, "eval@test.gr")
    other = app.test_client()
    login(other, "admin@test.gr")
    evaluator_id = query(app, "SELECT id FROM users WHERE email='eval@test.gr'")[0]["id"]
    other.post(f"/admin/users/{evaluator_id}/toggle")
    assert client.get("/evaluator/").status_code == 302          # session ended
    assert login(client, "eval@test.gr").status_code == 401


def test_next_parameter_cannot_redirect_to_another_site(client):
    response = client.post("/login?next=https://evil.example/", data={"email": "admin@test.gr",
                                                                      "password": "staff1234"})
    assert response.headers["Location"].endswith("/admin/")


def test_password_change_ends_other_sessions(app, client):
    login(client, "admin@test.gr")
    second = app.test_client()
    login(second, "admin@test.gr")
    response = client.post("/account/password", data={"current_password": "staff1234",
                                                      "new_password": "new-pass-2026",
                                                      "confirm_password": "new-pass-2026"})
    assert response.status_code == 302
    assert client.get("/admin/").status_code == 200
    assert second.get("/admin/").status_code == 302
