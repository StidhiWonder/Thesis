"""The life of an application, driven through the web interface."""
import pytest

from conftest import (VALID_SET, fill_application, login, logout, query, register,
                      status_of, submit, upload)
from fakelos import db
from fakelos.constants import STATUS_LABELS, TRANSITIONS
from fakelos.services import workflow

SCORES = {"score_academic": "8", "score_research": "7,5", "score_motivation": "9",
          "score_recommendations": "8", "comments": "Καλός φάκελος."}


def switch(client, email):
    logout(client)
    login(client, email)


def test_complete_dossier_passes_the_check(app, complete_application):
    row = query(app, "SELECT * FROM applications")[0]
    assert row["protocol_no"].startswith("ΜΠΣ-") and row["submitted_at"]
    assert {d["ai_status"] for d in query(app, "SELECT ai_status FROM documents")} == {"valid"}
    history = [h["new_status"] for h in query(app, "SELECT new_status FROM status_history ORDER BY id")]
    assert history == ["DRAFT", "SUBMITTED", "AI_CHECKING", "COMPLETE"]


def test_submission_requires_both_declarations(app, applicant, program_id):
    app_id = fill_application(applicant, program_id)
    applicant.post(f"/applicant/applications/{app_id}/review", data={"gdpr_consent": "1"})
    assert status_of(app, app_id) == "DRAFT"


def test_missing_document_and_low_grade_make_the_application_incomplete(app, applicant, program_id):
    documents = {k: v for k, v in VALID_SET.items() if k != "declaration"}
    app_id = fill_application(applicant, program_id, documents=documents)
    submit(applicant, app_id)
    assert status_of(app, app_id) == "INCOMPLETE"
    page = applicant.get(f"/applicant/applications/{app_id}/check").get_data(as_text=True)
    assert "Υπεύθυνη δήλωση" in page


def test_incomplete_application_is_corrected_and_resubmitted_with_same_protocol(app, applicant, program_id):
    documents = {**VALID_SET, "degree": "11_ΛΑΘΟΣ_Pistopoiitiko_IEK.pdf"}
    app_id = fill_application(applicant, program_id, documents=documents)
    submit(applicant, app_id)
    assert status_of(app, app_id) == "INCOMPLETE"
    protocol = query(app, "SELECT protocol_no FROM applications")[0]["protocol_no"]

    applicant.post(f"/applicant/applications/{app_id}/reopen")
    assert status_of(app, app_id) == "DRAFT"
    upload(applicant, app_id, "degree", VALID_SET["degree"])
    submit(applicant, app_id)
    assert status_of(app, app_id) == "COMPLETE"
    assert query(app, "SELECT protocol_no FROM applications")[0]["protocol_no"] == protocol


def test_same_programme_cannot_be_applied_for_twice(app, complete_application, applicant, program_id):
    second = fill_application(applicant, program_id)
    submit(applicant, second)
    assert status_of(app, second) == "DRAFT"


def test_closed_programme_does_not_accept_submissions(app, applicant, program_id):
    app_id = fill_application(applicant, program_id)
    with app.app_context():
        db.execute("UPDATE programs SET deadline='2020-01-01'")
        db.commit()
    submit(applicant, app_id)
    assert status_of(app, app_id) == "DRAFT"


def test_only_never_submitted_drafts_can_be_deleted(app, complete_application, applicant, program_id):
    applicant.post(f"/applicant/applications/{complete_application}/delete")
    assert len(query(app, "SELECT id FROM applications")) == 1
    draft = fill_application(applicant, program_id, documents={"cv": VALID_SET["cv"]})
    applicant.post(f"/applicant/applications/{draft}/delete")
    assert len(query(app, "SELECT id FROM applications")) == 1
    assert len(query(app, "SELECT id FROM documents WHERE application_id=?", [draft])) == 0


def test_evaluation_interview_and_acceptance(app, complete_application, applicant, program_id):
    app_id = complete_application
    with app.app_context():
        db.execute("UPDATE programs SET requires_interview=1")
        db.commit()

    switch(applicant, "eval@test.gr")
    assert applicant.get(f"/evaluator/applications/{app_id}").status_code == 200
    assert status_of(app, app_id) == "UNDER_EVALUATION"
    assert applicant.post(f"/evaluator/applications/{app_id}", data=SCORES).status_code == 302
    assert status_of(app, app_id) == "INTERVIEW_REQUIRED"
    evaluation = query(app, "SELECT * FROM evaluations")[0]
    assert evaluation["average_score"] == 8.13             # 8,125 rounds half up

    switch(applicant, "eval2@test.gr")                      # a second, independent opinion
    applicant.post(f"/evaluator/applications/{app_id}", data={**SCORES, "score_academic": "6"})
    assert len(query(app, "SELECT id FROM evaluations")) == 2

    switch(applicant, "admin@test.gr")
    applicant.post("/admin/interviews/slots", data={"slot_date": "2099-05-20", "start_time": "10:00",
                                                     "end_time": "11:00", "duration": "30",
                                                     "location": "Αίθουσα 1"})
    slots = query(app, "SELECT * FROM interview_slots ORDER BY slot_time")
    assert [s["slot_time"] for s in slots] == ["10:00", "10:30"]

    logout(applicant)
    login(applicant, "giannis@example.org", "test1234")
    applicant.post(f"/applicant/applications/{app_id}/interview", data={"slot_id": slots[0]["id"]})
    assert status_of(app, app_id) == "INTERVIEW_SCHEDULED"
    applicant.post(f"/applicant/applications/{app_id}/interview", data={"slot_id": slots[1]["id"]})
    booked = {s["slot_time"]: s["booked_count"] for s in query(app, "SELECT * FROM interview_slots")}
    assert booked == {"10:00": 0, "10:30": 1}               # rebooking frees the first slot

    switch(applicant, "admin@test.gr")
    interview_id = query(app, "SELECT id FROM interviews")[0]["id"]
    applicant.post(f"/admin/interviews/{interview_id}", data={"action": "complete", "notes": "ΟΚ"})
    assert status_of(app, app_id) == "INTERVIEWED"
    applicant.post(f"/admin/applications/{app_id}/status", data={"status": "ACCEPTED"})
    assert status_of(app, app_id) == "ACCEPTED"
    titles = [n["title"] for n in query(app, "SELECT title FROM notifications n JOIN users u "
                                             "ON u.id=n.user_id WHERE u.role='applicant'")]
    assert any("Έγινε δεκτή" in title for title in titles)


def test_scores_outside_the_scale_are_refused(app, complete_application, applicant):
    switch(applicant, "eval@test.gr")
    applicant.post(f"/evaluator/applications/{complete_application}", data={**SCORES, "score_academic": "11"})
    applicant.post(f"/evaluator/applications/{complete_application}", data={**SCORES, "score_academic": ""})
    assert query(app, "SELECT COUNT(*) AS c FROM evaluations")[0]["c"] == 0


def test_rejection_needs_a_reason_and_is_final(app, complete_application, applicant):
    switch(applicant, "admin@test.gr")
    url = f"/admin/applications/{complete_application}/status"
    applicant.post(url, data={"status": "REJECTED", "comment": ""})
    assert status_of(app, complete_application) == "COMPLETE"
    applicant.post(url, data={"status": "REJECTED", "comment": "Εκπρόθεσμα δικαιολογητικά."})
    assert status_of(app, complete_application) == "REJECTED"
    applicant.post(url, data={"status": "ACCEPTED"})
    assert status_of(app, complete_application) == "REJECTED"


def test_admin_cannot_skip_stages(app, complete_application, applicant):
    switch(applicant, "admin@test.gr")
    applicant.post(f"/admin/applications/{complete_application}/status", data={"status": "ACCEPTED"})
    assert status_of(app, complete_application) == "COMPLETE"


def test_acceptances_cannot_exceed_the_places_of_the_programme(app, client, program_id):
    with app.app_context():
        db.execute("UPDATE programs SET max_positions=1")
        db.commit()
    ids = []
    for email in ("a@example.org", "b@example.org"):
        register(client, email=email)
        app_id = fill_application(client, program_id)
        submit(client, app_id)
        ids.append(app_id)
        switch(client, "eval@test.gr")
        client.post(f"/evaluator/applications/{app_id}", data=SCORES)
        logout(client)
    login(client, "admin@test.gr")
    for app_id in ids:
        client.post(f"/admin/applications/{app_id}/status", data={"status": "ACCEPTED"})
    assert [status_of(app, i) for i in ids] == ["ACCEPTED", "EVALUATED"]


def test_a_slot_cannot_be_booked_twice(app, client, program_id):
    with app.app_context():
        db.execute("UPDATE programs SET requires_interview=1")
        db.commit()
    ids = []
    for email in ("a@example.org", "b@example.org"):
        register(client, email=email)
        app_id = fill_application(client, program_id)
        submit(client, app_id)
        ids.append(app_id)
        switch(client, "eval@test.gr")
        client.post(f"/evaluator/applications/{app_id}", data=SCORES)
        logout(client)
    login(client, "admin@test.gr")
    client.post("/admin/interviews/slots", data={"slot_date": "2099-05-20", "start_time": "10:00",
                                                  "end_time": "10:30", "duration": "30"})
    slot_id = query(app, "SELECT id FROM interview_slots")[0]["id"]
    for email, app_id in zip(("a@example.org", "b@example.org"), ids):
        logout(client)
        login(client, email, "test1234")
        client.post(f"/applicant/applications/{app_id}/interview", data={"slot_id": slot_id})
    assert [status_of(app, i) for i in ids] == ["INTERVIEW_SCHEDULED", "INTERVIEW_REQUIRED"]
    assert query(app, "SELECT booked_count FROM interview_slots")[0]["booked_count"] == 1


def test_state_machine_refuses_undeclared_transitions(app, complete_application):
    with app.test_request_context():
        with pytest.raises(workflow.WorkflowError):
            workflow.change_status(complete_application, "ACCEPTED")
        with pytest.raises(workflow.WorkflowError):
            workflow.change_status(complete_application, "DRAFT")


def test_transition_table_is_consistent():
    assert set(TRANSITIONS) == set(STATUS_LABELS)
    assert all(target in STATUS_LABELS for targets in TRANSITIONS.values() for target in targets)
    assert TRANSITIONS["ACCEPTED"] == TRANSITIONS["REJECTED"] == set()
