"""Fictional demonstration data.

Everything is created through the same services the web interface uses,
so the demo database is always in a state the application itself could
have produced. All people, grades and documents are invented.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from werkzeug.datastructures import FileStorage
from werkzeug.security import generate_password_hash

from . import db
from .services import (completeness, documents, evaluations, interviews,
                       privacy, programs, workflow)

DEMO_ACCOUNTS = [
    ("Γραμματεία", "admin@uni.gr", "admin1234"),
    ("Αξιολογητής", "evaluator@uni.gr", "eval1234"),
    ("Αξιολογητής", "evaluator2@uni.gr", "eval1234"),
    ("Υποψήφιος", "applicant@email.com", "test1234"),
]

WATERMARK = "ΔΕΙΓΜΑ ΓΙΑ ΕΠΙΔΕΙΞΗ ΛΟΓΙΣΜΙΚΟΥ — ΔΕΝ ΑΠΟΤΕΛΕΙ ΕΠΙΣΗΜΟ ΕΓΓΡΑΦΟ"

# Files of the sample set, by document type (holder: Ιωάννης Παπαδόπουλος)
SAMPLE_FILES = {
    "degree": "01_Ptychio_ΔΕΙΓΜΑ.pdf",
    "transcript": "02_Analytiki_Vathmologia_ΔΕΙΓΜΑ.pdf",
    "cv": "03_Viografiko_CV_ΔΕΙΓΜΑ.pdf",
    "motivation": "04_Epistoli_Kinitron_ΔΕΙΓΜΑ.pdf",
    "recommendation": "05_Systatiki_Epistoli_ΔΕΙΓΜΑ.pdf",
    "language": "06_Pistopoiitiko_Glossas_IELTS_ΔΕΙΓΜΑ.pdf",
    "portfolio": "07_Portfolio_Ergon_ΔΕΙΓΜΑ.pdf",
    "work_proof": "08_Vevaiosi_Proypiresias_ΔΕΙΓΜΑ.pdf",
    "declaration": "09_Ypefthini_Dilosi_ΔΕΙΓΜΑ.pdf",
}
WRONG_DECLARATION = "10_ΛΑΘΟΣ_Ypefthini_Dilosi_allou_prosopou.pdf"
WRONG_DEGREE = "11_ΛΑΘΟΣ_Pistopoiitiko_IEK.pdf"


def _docx(paragraphs: list[str]) -> bytes:
    """A minimal Word file with one paragraph per string (standard library only)."""
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>"
                   for text in [WATERMARK, *paragraphs])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml",
                         '<?xml version="1.0" encoding="UTF-8"?>'
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                         '</Types>')
        archive.writestr("_rels/.rels",
                         '<?xml version="1.0" encoding="UTF-8"?>'
                         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                         '</Relationships>')
        archive.writestr("word/document.xml",
                         '<?xml version="1.0" encoding="UTF-8"?>'
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f'<w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


def _persona_documents(p: dict) -> dict[str, list[str]]:
    """Text of a consistent set of documents for an invented applicant."""
    name = f"{p['first']} {p['last']}"
    gpa = str(p["gpa"]).replace(".", ",")
    return {
        "degree": ["ΕΛΛΗΝΙΚΗ ΔΗΜΟΚΡΑΤΙΑ", p["institution"].upper(), p["department"], "ΠΤΥΧΙΟ",
                   f"Ο/Η {name} του {p['father']} περάτωσε τις σπουδές του/της και αναγορεύεται "
                   f"πτυχιούχος του Τμήματος. Τίτλος σπουδών: {p['degree']}.",
                   f"Βαθμός πτυχίου: {gpa} ({p['gpa']}). Έτος αποφοίτησης: {p['year']}."],
        "transcript": [p["institution"], p["department"], "ΠΙΣΤΟΠΟΙΗΤΙΚΟ ΑΝΑΛΥΤΙΚΗΣ ΒΑΘΜΟΛΟΓΙΑΣ",
                       f"Φοιτητής/τρια: {name}. Έτος αποφοίτησης: {p['year']}.",
                       "Δομές Δεδομένων 8 · Βάσεις Δεδομένων 9 · Λειτουργικά Συστήματα 7 · "
                       "Τεχνολογία Λογισμικού 8 · Δίκτυα Υπολογιστών 7",
                       f"Τελικός βαθμός πτυχίου: {gpa} ({p['gpa']})."],
        "cv": ["ΒΙΟΓΡΑΦΙΚΟ ΣΗΜΕΙΩΜΑ", name,
               f"Σπουδές: {p['degree']}, {p['institution']} ({p['year']}).",
               "Επαγγελματική εμπειρία: πρακτική άσκηση σε εταιρεία λογισμικού.",
               "Δεξιότητες: Python, SQL, Git. Γλώσσες: Ελληνικά, Αγγλικά."],
        "motivation": ["ΕΠΙΣΤΟΛΗ ΚΙΝΗΤΡΩΝ", f"Του/της {name}",
                       "Με την παρούσα επιστολή εκφράζω τα κίνητρά μου για την παρακολούθηση του "
                       "μεταπτυχιακού προγράμματος. Επιθυμώ να εμβαθύνω στο αντικείμενο και να "
                       "συνδέσω τις σπουδές μου με την επαγγελματική μου πορεία.", name],
        "declaration": ["ΥΠΕΥΘΥΝΗ ΔΗΛΩΣΗ (άρθρο 8 Ν. 1599/1986)",
                        f"Ο/Η δηλών/ούσα: {name}, του {p['father']}.",
                        "Με ατομική μου ευθύνη και γνωρίζοντας τις κυρώσεις του νόμου, δηλώνω "
                        "υπεύθυνα ότι τα στοιχεία της αίτησής μου είναι αληθή.",
                        f"Ο/Η δηλών/ούσα: {name}"],
        "language": ["CERTIFICATE OF PROFICIENCY IN ENGLISH — Πιστοποιητικό γλωσσομάθειας",
                     f"Candidate / Υποψήφιος: {name}", "Level: C1. Overall result: Pass."],
        "work_proof": ["ΒΕΒΑΙΩΣΗ ΠΡΟΫΠΗΡΕΣΙΑΣ",
                       f"Βεβαιώνεται ότι ο/η {name} απασχολήθηκε στην εταιρεία μας ως προγραμματιστής "
                       f"από τον Σεπτέμβριο {p['year']} έως σήμερα, με πλήρη απασχόληση.",
                       "Η βεβαίωση προϋπηρεσίας χορηγείται για κάθε νόμιμη χρήση."],
    }


PERSONAS = [
    dict(first="Κατερίνα", last="Γεωργίου", father="Νικολάου", email="k.georgiou@example.org",
         institution="Αριστοτέλειο Πανεπιστήμιο Θεσσαλονίκης", department="Τμήμα Πληροφορικής",
         degree="Πτυχίο Πληροφορικής", gpa=7.9, year=2023, program=0, days_ago=6, path="complete"),
    dict(first="Δημήτρης", last="Νικολάου", father="Αθανασίου", email="d.nikolaou@example.org",
         institution="Πανεπιστήμιο Πειραιώς", department="Τμήμα Πληροφορικής",
         degree="Πτυχίο Πληροφορικής", gpa=8.4, year=2022, program=0, days_ago=19, path="interview"),
    dict(first="Σοφία", last="Αλεξίου", father="Παναγιώτη", email="s.alexiou@example.org",
         institution="Εθνικό Μετσόβιο Πολυτεχνείο",
         department="Σχολή Ηλεκτρολόγων Μηχανικών και Μηχανικών Υπολογιστών",
         degree="Δίπλωμα Ηλεκτρολόγου Μηχανικού και Μηχανικού Υπολογιστών", gpa=9.1, year=2024,
         program=1, days_ago=34, path="accepted"),
    dict(first="Πέτρος", last="Μακρής", father="Ιωάννη", email="p.makris@example.org",
         institution="Πανεπιστήμιο Ιωαννίνων",
         department="Τμήμα Μηχανικών Ηλεκτρονικών Υπολογιστών και Πληροφορικής",
         degree="Δίπλωμα Μηχανικού Η/Υ και Πληροφορικής", gpa=7.1, year=2021, program=1,
         days_ago=41, path="rejected"),
    dict(first="Άννα", last="Βασιλείου", father="Στέφανου", email="a.vasileiou@example.org",
         institution="Πανεπιστήμιο Κρήτης", department="Τμήμα Επιστήμης Υπολογιστών",
         degree="Πτυχίο Επιστήμης Υπολογιστών", gpa=5.8, year=2020, program=2, days_ago=3,
         path="incomplete"),
    dict(first="Χρήστος", last="Οικονόμου", father="Γεωργίου", email="c.oikonomou@example.org",
         institution="Οικονομικό Πανεπιστήμιο Αθηνών", department="Τμήμα Πληροφορικής",
         degree="Πτυχίο Πληροφορικής", gpa=8.0, year=2019, program=2, days_ago=11,
         path="under_evaluation"),
]


def _user(email, password, first, last, role, consent=False) -> int:
    now = db.utcnow()
    return db.execute(
        "INSERT INTO users (email, password_hash, first_name, last_name, role, gdpr_consent, "
        "gdpr_consent_date, created_at) VALUES (?,?,?,?,?,?,?,?)",
        [email, generate_password_hash(password), first, last, role, int(consent),
         now if consent else None, now]).lastrowid


def _upload(app_id: int, doc_type: str, filename: str, data: bytes) -> None:
    mimetype = ("application/pdf" if filename.endswith(".pdf") else
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    documents.save(app_id, doc_type, FileStorage(io.BytesIO(data), filename=filename,
                                                 content_type=mimetype))


def _fill(app_id: int, program_id: int, **fields) -> None:
    fields["program_id"] = program_id
    assignments = ", ".join(f"{name}=?" for name in fields)
    db.execute(f"UPDATE applications SET {assignments} WHERE id=?", [*fields.values(), app_id])


def _submit(app_id: int) -> dict:
    workflow.submit(workflow.get(app_id), retention_consent=False)
    return completeness.run_check(app_id)


def _backdate(app_id: int, days: int) -> None:
    """Spread the demo submissions over the past weeks."""
    if not days:
        return
    iso = "strftime('%Y-%m-%dT%H:%M:%S', {col}, ?)"
    shift = f"-{days} days"
    db.execute(f"UPDATE applications SET created_at={iso.format(col='created_at')}, "
               f"submitted_at={iso.format(col='submitted_at')}, "
               f"updated_at={iso.format(col='updated_at')} WHERE id=?",
               [shift, shift, f"-{max(days - 2, 0)} days", app_id])
    db.execute(f"UPDATE status_history SET created_at={iso.format(col='created_at')} "
               "WHERE application_id=?", [shift, app_id])


def _score(app_id: int, evaluator_id: int, scores: tuple, comment: str, flagged: bool = False) -> None:
    evaluator = db.query_one("SELECT * FROM users WHERE id=?", [evaluator_id])
    names = ("score_academic", "score_research", "score_motivation", "score_recommendations")
    evaluations.submit(workflow.get(app_id), evaluator, dict(zip(names, scores)), comment, flagged)


def run(samples: Path) -> dict:
    today = date.today()
    admin = _user("admin@uni.gr", "admin1234", "Ελένη", "Καραγιάννη", "admin")
    ev1 = _user("evaluator@uni.gr", "eval1234", "Νίκος", "Αντωνίου", "evaluator")
    ev2 = _user("evaluator2@uni.gr", "eval1234", "Μαρία", "Δημητρίου", "evaluator")
    main = _user("applicant@email.com", "test1234", "Γιάννης", "Παπαδόπουλος", "applicant", True)

    # --- programmes, each with its own requirements ---------------------
    p_cs = programs.create_program(
        "ΠΜΣ Προηγμένα Συστήματα Πληροφορικής",
        "Ανάπτυξη λογισμικού, κατανεμημένα συστήματα και τεχνητή νοημοσύνη.",
        30, (today + timedelta(days=45)).isoformat(), 6.5, requires_interview=True)
    p_ds = programs.create_program(
        "ΠΜΣ Επιστήμη Δεδομένων και Μηχανική Μάθηση",
        "Στατιστική μάθηση, μεγάλα δεδομένα και εφαρμογές τους.",
        25, (today + timedelta(days=30)).isoformat(), 7.0, requires_interview=True)
    db.execute("UPDATE program_documents SET is_required=1 WHERE program_id=? AND doc_type='language'",
               [p_ds])
    programs.add_document(p_ds, "portfolio", "Portfolio έργων", False, True, True,
                          "Παρουσίαση έργων ή εργασιών του υποψηφίου (σύνδεσμοι, περιγραφές, "
                          "αποθετήρια κώδικα).")
    db.execute("UPDATE programs SET required_fields=? WHERE id=?",
               [json.dumps(["program_id", "phone", "institution", "degree_title", "gpa",
                            "graduation_year", "english_level"]), p_ds])
    p_mgmt = programs.create_program(
        "ΠΜΣ Διοίκηση Τεχνολογίας και Καινοτομίας",
        "Για στελέχη με επαγγελματική εμπειρία· απαιτείται βεβαίωση προϋπηρεσίας.",
        40, (today + timedelta(days=60)).isoformat(), 6.0)
    programs.add_document(p_mgmt, "work_proof", "Βεβαίωση προϋπηρεσίας", True, True, True,
                          "Βεβαίωση εργοδότη για την προϋπηρεσία του υποψηφίου, με τη θέση και "
                          "το χρονικό διάστημα απασχόλησης.")
    db.execute("UPDATE programs SET required_fields=? WHERE id=?",
               [json.dumps(["program_id", "phone", "institution", "degree_title", "gpa",
                            "work_experience"]), p_mgmt])
    p_closed = programs.create_program(
        "ΠΜΣ Κυβερνοασφάλεια (χειμερινός κύκλος)", "Ο κύκλος υποβολής αιτήσεων έχει κλείσει.",
        20, (today - timedelta(days=20)).isoformat(), 6.5)
    program_ids = [p_cs, p_ds, p_mgmt]

    # --- interview slots on the next working days -----------------------
    day = today + timedelta(days=5)
    added = 0
    while added < 3:
        if day.weekday() < 5:
            interviews.create_slots(None, day.isoformat(), "10:00", "13:00", 30,
                                    "Αίθουσα συνεδριάσεων, 3ος όροφος", admin)
            added += 1
        day += timedelta(days=1)

    # --- invented applicants, one per stage of the workflow --------------
    for persona in PERSONAS:
        user_id = _user(persona["email"], "demo-" + persona["email"][:6] + "1", persona["first"],
                        persona["last"], "applicant", True)
        app_id = workflow.create_draft(user_id)
        program_id = program_ids[persona["program"]]
        _fill(app_id, program_id, phone="2101234567", nationality="Ελληνική",
              date_of_birth=f"{persona['year'] - 23}-05-14", institution=persona["institution"],
              degree_title=persona["degree"], gpa=persona["gpa"], graduation_year=persona["year"],
              english_level="C1", work_experience="Προγραμματιστής σε εταιρεία λογισμικού.")
        texts = _persona_documents(persona)
        wanted = ["degree", "transcript", "cv", "motivation", "declaration"]
        if program_id == p_ds:
            wanted.append("language")
        if program_id == p_mgmt and persona["path"] != "incomplete":
            wanted.append("work_proof")           # «incomplete» lacks a required document
        for doc_type in wanted:
            _upload(app_id, doc_type, f"{doc_type}_{persona['last']}.docx", _docx(texts[doc_type]))
        _submit(app_id)

        path = persona["path"]
        if path in ("interview", "accepted", "rejected"):
            good = path != "rejected"
            _score(app_id, ev1, (8.5, 8.0, 9.0, 8.0) if good else (5.5, 4.0, 5.0, 5.0),
                   "Πολύ καλό ακαδημαϊκό υπόβαθρο και σαφείς στόχοι." if good
                   else "Περιορισμένη συνάφεια των σπουδών με το αντικείμενο του προγράμματος.")
            _score(app_id, ev2, (9.0, 7.5, 8.5, 8.5) if good else (6.0, 4.5, 5.0, 4.5),
                   "Ισχυρός φάκελος." if good else "Ο φάκελος δεν τεκμηριώνει επαρκή προετοιμασία.",
                   flagged=not good)
            application = workflow.get(app_id)
            if path == "rejected":
                workflow.change_status(app_id, "REJECTED",
                                       "Η βαθμολογία της επιτροπής είναι κάτω από τη βάση.", admin)
                db.execute("UPDATE applications SET decision_note=? WHERE id=?",
                           ["Η βαθμολογία της επιτροπής είναι κάτω από τη βάση.", app_id])
            else:
                slot = interviews.available_slots(application["program_id"])[0]
                interviews.book(application, slot["id"], "")
                if path == "accepted":
                    interviews.complete(db.query_one("SELECT * FROM interviews WHERE application_id=?",
                                                     [app_id]), "Πολύ καλή εικόνα στη συνέντευξη.", admin)
                    workflow.change_status(app_id, "ACCEPTED", "Απόφαση επιτροπής επιλογής.", admin)
        elif path == "under_evaluation":
            evaluations.mark_opened(workflow.get(app_id),
                                    db.query_one("SELECT * FROM users WHERE id=?", [ev1]))
        _backdate(app_id, persona["days_ago"])

    # --- the main demo applicant, with the real sample PDFs ---------------
    common = dict(phone="6912345678", nationality="Ελληνική", date_of_birth="2001-03-12",
                  address="Καραολή & Δημητρίου 80, Πειραιάς", institution="Πανεπιστήμιο Πατρών",
                  degree_title="Μηχανικών Η/Υ και Πληροφορικής", gpa=8.7, graduation_year=2024,
                  english_level="C1", english_cert="IELTS Academic 7.5",
                  work_experience="Προγραμματιστής λογισμικού (2024–σήμερα).")
    have_samples = all((samples / name).is_file() for name in
                       [*SAMPLE_FILES.values(), WRONG_DECLARATION, WRONG_DEGREE])
    if have_samples:
        def sample(name: str) -> bytes:
            return (samples / name).read_bytes()

        # (a) a correct dossier that reaches the interview stage
        app_ok = workflow.create_draft(main)
        _fill(app_ok, p_ds, **common)
        for doc_type in ("degree", "transcript", "cv", "motivation", "declaration", "language",
                         "recommendation", "portfolio"):
            _upload(app_ok, doc_type, SAMPLE_FILES[doc_type], sample(SAMPLE_FILES[doc_type]))
        _submit(app_ok)
        _score(app_ok, ev1, (9.0, 8.0, 8.5, 9.0), "Εξαιρετικός φάκελος, συναφές πτυχίο.")
        _backdate(app_ok, 9)

        # (b) the two rejections the supervisor asked to see: a vocational
        #     certificate instead of a degree and somebody else's declaration
        app_bad = workflow.create_draft(main)
        _fill(app_bad, p_cs, **common)
        for doc_type in ("transcript", "cv", "motivation"):
            _upload(app_bad, doc_type, SAMPLE_FILES[doc_type], sample(SAMPLE_FILES[doc_type]))
        _upload(app_bad, "degree", WRONG_DEGREE, sample(WRONG_DEGREE))
        _upload(app_bad, "declaration", WRONG_DECLARATION, sample(WRONG_DECLARATION))
        _submit(app_bad)
        _backdate(app_bad, 1)

    # --- one open data-subject request for the privacy desk ----------------
    anna = db.query_one("SELECT * FROM users WHERE email='a.vasileiou@example.org'")
    privacy.create_request(anna, "correction",
                           "Ο βαθμός πτυχίου μου είναι 6,8 και όχι 5,8· πληκτρολογήθηκε λάθος.")

    return {"programs": db.scalar("SELECT COUNT(*) FROM programs"),
            "users": db.scalar("SELECT COUNT(*) FROM users"),
            "applications": db.scalar("SELECT COUNT(*) FROM applications"),
            "closed_program": p_closed,
            "seeded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
