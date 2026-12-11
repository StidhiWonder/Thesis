"""Every page renders for its role on a populated database (smoke test)."""
import pytest

from conftest import SAMPLES, login
from fakelos import db, seed

PAGES = {
    ("applicant@email.com", "test1234"): [
        "/applicant/", "/applicant/applications", "/applicant/privacy", "/account/notifications",
        "/account/password", "/applicant/applications/7", "/applicant/applications/7/check",
        "/applicant/applications/7/interview", "/applicant/applications/8",
        "/applicant/applications/8/check"],
    ("evaluator@uni.gr", "eval1234"): [
        "/evaluator/", "/evaluator/?view=done", "/evaluator/applications/1", "/evaluator/applications/7"],
    ("admin@uni.gr", "admin1234"): [
        "/admin/", "/admin/applications", "/admin/applications?status=INCOMPLETE&q=Παπα",
        "/admin/applications/8", "/admin/applications/3", "/admin/programs", "/admin/programs/2",
        "/admin/interviews", "/admin/users", "/admin/users?role=evaluator", "/admin/statistics",
        "/admin/privacy", "/admin/applications/export.csv"],
}


@pytest.fixture()
def seeded(app):
    with app.test_request_context():
        db.execute("DELETE FROM program_documents")
        db.execute("DELETE FROM programs")
        db.execute("DELETE FROM users")
        seed.run(SAMPLES)
        db.commit()
    return app


@pytest.mark.parametrize("account", list(PAGES))
def test_pages_render(seeded, account):
    client = seeded.test_client()
    assert login(client, *account).status_code == 302
    for url in PAGES[account]:
        response = client.get(url)
        assert response.status_code == 200, f"{url}: {response.status_code}"


def test_wizard_pages_render_for_a_new_draft(seeded):
    client = seeded.test_client()
    login(client, "applicant@email.com", "test1234")
    location = client.post("/applicant/applications/new", data={"program_id": 4}).headers["Location"]
    base = location.rsplit("/step/", 1)[0]
    for page in ("/step/1", "/step/2", "/step/3", "/review"):
        assert client.get(base + page).status_code == 200, page


def test_unknown_page_shows_the_error_page(client):
    response = client.get("/no-such-page")
    assert response.status_code == 404 and "Η σελίδα δεν βρέθηκε" in response.get_data(as_text=True)
