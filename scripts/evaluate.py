"""Reproducible evaluation of the completeness check (thesis, chapter 5).

Runs the twelve sample documents and twelve application scenarios through
the real application (web interface, temporary database) and writes the
observed results next to the expected ones.

    python scripts/evaluate.py                 # rule engine, nothing leaves the machine
    python scripts/evaluate.py --engine llm    # language model from AI_* environment variables

Output: results/evaluation_<engine>.json and .md
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fakelos import create_app, db  # noqa: E402
from fakelos.services import programs  # noqa: E402

SAMPLES = ROOT / "sample_documents"

# code -> (file, what it is, type it is meant for, is it acceptable there)
DOCUMENTS = {
    "D01": ("01_Ptychio_ΔΕΙΓΜΑ.pdf", "Πτυχίο πανεπιστημίου", "degree", True),
    "D02": ("02_Analytiki_Vathmologia_ΔΕΙΓΜΑ.pdf", "Αναλυτική βαθμολογία", "transcript", True),
    "D03": ("03_Viografiko_CV_ΔΕΙΓΜΑ.pdf", "Βιογραφικό σημείωμα", "cv", True),
    "D04": ("04_Epistoli_Kinitron_ΔΕΙΓΜΑ.pdf", "Επιστολή κινήτρων", "motivation", True),
    "D05": ("05_Systatiki_Epistoli_ΔΕΙΓΜΑ.pdf", "Συστατική επιστολή", "recommendation", True),
    "D06": ("06_Pistopoiitiko_Glossas_IELTS_ΔΕΙΓΜΑ.pdf", "Πιστοποιητικό γλωσσομάθειας", "language", True),
    "D07": ("07_Portfolio_Ergon_ΔΕΙΓΜΑ.pdf", "Portfolio έργων", "portfolio", True),
    "D08": ("08_Vevaiosi_Proypiresias_ΔΕΙΓΜΑ.pdf", "Βεβαίωση προϋπηρεσίας", "work_proof", True),
    "D09": ("09_Ypefthini_Dilosi_ΔΕΙΓΜΑ.pdf", "Υπεύθυνη δήλωση του υποψηφίου", "declaration", True),
    "D10": ("10_ΛΑΘΟΣ_Ypefthini_Dilosi_allou_prosopou.pdf", "Υπεύθυνη δήλωση άλλου προσώπου",
            "declaration", False),
    "D11": ("11_ΛΑΘΟΣ_Pistopoiitiko_IEK.pdf", "Βεβαίωση κατάρτισης ΙΕΚ", "degree", False),
    "D12": ("00_ΛΑΘΟΣ_Logariasmos_Revmatos.pdf", "Λογαριασμός ρεύματος (άσχετο έγγραφο)", "degree", False),
}
BASE = {"degree": "D01", "transcript": "D02", "cv": "D03", "motivation": "D04", "declaration": "D09"}
DECLARED = {"institution": "Πανεπιστήμιο Πατρών", "degree_title": "Μηχανικών Η/Υ και Πληροφορικής",
            "gpa": "8,7", "graduation_year": "2024", "english_level": "C1"}

# Scenarios: code, title, programme variant, documents by slot, overrides, expected state
SCENARIOS = [
    ("S01", "Πλήρης φάκελος με τα βασικά δικαιολογητικά", "basic", BASE, {}, "COMPLETE"),
    ("S02", "Πλήρης φάκελος με προαιρετικά και πρόσθετα δικαιολογητικά", "extended",
     {**BASE, "recommendation": "D05", "language": "D06", "portfolio": "D07"}, {}, "COMPLETE"),
    ("S03", "Πρόγραμμα με δικαιολογητικό που όρισε ο διαχειριστής (προϋπηρεσία)", "work",
     {**BASE, "work_proof": "D08"}, {}, "COMPLETE"),
    ("S04", "Βεβαίωση ΙΕΚ στη θέση του πτυχίου", "basic", {**BASE, "degree": "D11"}, {}, "INCOMPLETE"),
    ("S05", "Υπεύθυνη δήλωση άλλου προσώπου", "basic", {**BASE, "declaration": "D10"}, {}, "INCOMPLETE"),
    ("S06", "Άσχετο έγγραφο στη θέση του πτυχίου", "basic", {**BASE, "degree": "D12"}, {}, "INCOMPLETE"),
    ("S07", "Λείπει υποχρεωτικό δικαιολογητικό (υπεύθυνη δήλωση)", "basic",
     {k: v for k, v in BASE.items() if k != "declaration"}, {}, "INCOMPLETE"),
    ("S08", "Δηλωμένος βαθμός διαφορετικός από τον βαθμό του πτυχίου", "basic", BASE, {"gpa": "9,6"},
     "INCOMPLETE"),
    ("S09", "Βαθμός κάτω από το ελάχιστο όριο του προγράμματος", "strict", BASE, {}, "INCOMPLETE"),
    ("S10", "Έγκυρο έγγραφο σε λάθος θέση (βιογραφικό ως πτυχίο)", "basic", {**BASE, "degree": "D03"}, {},
     "INCOMPLETE"),
    ("S11", "Λείπει δικαιολογητικό που όρισε ο διαχειριστής", "work", BASE, {}, "INCOMPLETE"),
    ("S12", "Διόρθωση και επανυποβολή του S04 με το σωστό πτυχίο", "basic", {**BASE, "degree": "D11"},
     {"fix": {"degree": "D01"}}, "COMPLETE"),
]


def make_programs() -> dict[str, int]:
    ids = {"basic": programs.create_program("ΠΜΣ Βασικό", "", 50, None, 6.5)}
    ids["extended"] = programs.create_program("ΠΜΣ Εκτεταμένο", "", 50, None, 6.5)
    programs.add_document(ids["extended"], "portfolio", "Portfolio έργων", False, True, True,
                          "Παρουσίαση έργων ή εργασιών του υποψηφίου.")
    ids["work"] = programs.create_program("ΠΜΣ Με προϋπηρεσία", "", 50, None, 6.5)
    programs.add_document(ids["work"], "work_proof", "Βεβαίωση προϋπηρεσίας", True, True, True,
                          "Βεβαίωση εργοδότη για την προϋπηρεσία του υποψηφίου.")
    ids["strict"] = programs.create_program("ΠΜΣ Υψηλής βάσης", "", 50, None, 9.0)
    return ids


class Runner:
    def __init__(self, app):
        self.app = app
        self.client = app.test_client()
        self.counter = 0
        with app.test_request_context():
            self.programs = make_programs()
            db.commit()

    def new_applicant(self) -> None:
        self.counter += 1
        self.client.post("/logout")
        response = self.client.post("/register", data={
            "first_name": "Γιάννης", "last_name": "Παπαδόπουλος", "password": "test1234",
            "password_confirm": "test1234", "gdpr_consent": "1",
            "email": f"candidate{self.counter}@example.org"})
        assert response.status_code == 302, "registration failed"

    def upload(self, app_id: int, slot: str, code: str) -> None:
        filename = DOCUMENTS[code][0]
        self.client.post(f"/applicant/applications/{app_id}/step/3", content_type="multipart/form-data",
                         data={"doc_type": slot, "file": (io.BytesIO((SAMPLES / filename).read_bytes()),
                                                          filename)})

    def application(self, variant: str, documents: dict, overrides: dict) -> int:
        self.new_applicant()
        program_id = self.programs[variant]
        location = self.client.post("/applicant/applications/new",
                                    data={"program_id": program_id}).headers["Location"]
        app_id = int(location.split("/")[-3])
        self.client.post(f"/applicant/applications/{app_id}/step/1",
                         data={"program_id": program_id, "phone": "6912345678"})
        self.client.post(f"/applicant/applications/{app_id}/step/2",
                         data={**DECLARED, **{k: v for k, v in overrides.items() if k != "fix"}})
        for slot, code in documents.items():
            self.upload(app_id, slot, code)
        return app_id

    def submit(self, app_id: int) -> float:
        started = time.perf_counter()
        self.client.post(f"/applicant/applications/{app_id}/review",
                         data={"gdpr_consent": "1", "truth_declaration": "1"})
        return (time.perf_counter() - started) * 1000

    def state(self, app_id: int) -> dict:
        with self.app.app_context():
            row = db.query_one("SELECT status, protocol_no, ai_check_result FROM applications WHERE id=?",
                               [app_id])
            return {"status": row["status"], "protocol": row["protocol_no"],
                    "result": json.loads(row["ai_check_result"] or "{}")}


def run(engine: str) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        config = {"TESTING": True, "DATABASE": os.path.join(folder, "eval.db"),
                  "UPLOAD_FOLDER": os.path.join(folder, "uploads"), "CSRF_ENABLED": False,
                  "SECRET_KEY": "evaluation", "LOGIN_MAX_ATTEMPTS": 10_000}
        if engine == "rules":
            config["AI_API_KEY"] = ""
        app = create_app(config)
        with app.app_context():
            from fakelos.services import llm
            active = llm.describe()
        if engine == "llm" and active["mode"] != "llm":
            raise SystemExit("Ορίστε AI_API_KEY (και AI_PROVIDER / AI_MODEL) για αξιολόγηση με μοντέλο.")
        runner = Runner(app)

        # --- A. every document on its own, in the slot it is meant for ----
        document_rows = []
        for code, (filename, description, slot, acceptable) in DOCUMENTS.items():
            variant = {"portfolio": "extended", "work_proof": "work"}.get(slot, "basic")
            app_id = runner.application(variant, {slot: code}, {})
            elapsed = runner.submit(app_id)
            check = runner.state(app_id)["result"]["document_checks"][0]
            expected = "valid" if acceptable else "mismatch"
            document_rows.append({
                "code": code, "file": filename, "description": description, "slot": slot,
                "expected": expected, "observed": check["status"], "comment": check["comment"],
                "ms": round(elapsed), "passed": check["status"] == expected})

        # --- B. application scenarios ---------------------------------------
        scenario_rows = []
        for code, title, variant, documents, overrides, expected in SCENARIOS:
            app_id = runner.application(variant, documents, overrides)
            elapsed = runner.submit(app_id)
            state = runner.state(app_id)
            used = sorted(set(documents.values()))
            note = ""
            if "fix" in overrides:
                first = state["status"]
                protocol = state["protocol"]
                runner.client.post(f"/applicant/applications/{app_id}/reopen")
                for slot, doc in overrides["fix"].items():
                    runner.upload(app_id, slot, doc)
                    used = sorted(set(used) | {doc})
                elapsed = runner.submit(app_id)
                state = runner.state(app_id)
                note = (f"Πρώτη υποβολή: {first}. Ίδιος αριθμός πρωτοκόλλου: "
                        f"{'ναι' if state['protocol'] == protocol else 'όχι'}.")
            scenario_rows.append({
                "code": code, "title": title, "documents": used, "expected": expected,
                "observed": state["status"], "issues": state["result"].get("issues", []),
                "score": state["result"].get("score"), "ms": round(elapsed), "note": note,
                "passed": state["status"] == expected})

        with app.app_context():
            calls = db.query_one("SELECT COUNT(*) AS n, SUM(outcome='ok') AS ok, AVG(duration_ms) AS ms "
                                 "FROM ai_calls")
            transfers = {"calls": calls["n"], "ok": calls["ok"] or 0,
                         "avg_ms": round(calls["ms"]) if calls["ms"] else None}

    accept_ok = sum(1 for r in document_rows if r["expected"] == "valid" and r["observed"] == "valid")
    reject_ok = sum(1 for r in document_rows if r["expected"] == "mismatch" and r["observed"] == "mismatch")
    return {
        "engine": active, "documents": document_rows, "scenarios": scenario_rows, "transfers": transfers,
        "summary": {
            "documents_total": len(document_rows), "documents_passed": sum(r["passed"] for r in document_rows),
            "valid_accepted": accept_ok, "valid_total": sum(r["expected"] == "valid" for r in document_rows),
            "invalid_rejected": reject_ok,
            "invalid_total": sum(r["expected"] == "mismatch" for r in document_rows),
            "scenarios_total": len(scenario_rows), "scenarios_passed": sum(r["passed"] for r in scenario_rows),
            "median_document_ms": sorted(r["ms"] for r in document_rows)[len(document_rows) // 2],
            "median_scenario_ms": sorted(r["ms"] for r in scenario_rows)[len(scenario_rows) // 2],
        },
    }


def to_markdown(report: dict) -> str:
    engine = report["engine"]
    name = f"γλωσσικό μοντέλο {engine['model']} ({engine['host']})" if engine["mode"] == "llm" else "κανόνες"
    lines = [f"# Αξιολόγηση ελέγχου πληρότητας — μηχανή: {name}", "",
             "## Α. Έγγραφα", "", "| Κωδ. | Έγγραφο | Θέση | Αναμενόμενο | Παρατηρήθηκε | ms | ✓ |",
             "|---|---|---|---|---|---|---|"]
    for r in report["documents"]:
        lines.append(f"| {r['code']} | {r['description']} | {r['slot']} | {r['expected']} | "
                     f"{r['observed']} | {r['ms']} | {'✓' if r['passed'] else '✗'} |")
    lines += ["", "## Β. Σενάρια", "", "| Κωδ. | Σενάριο | Έγγραφα | Αναμενόμενο | Παρατηρήθηκε | ms | ✓ |",
              "|---|---|---|---|---|---|---|"]
    for r in report["scenarios"]:
        lines.append(f"| {r['code']} | {r['title']} | {', '.join(r['documents'])} | {r['expected']} | "
                     f"{r['observed']} | {r['ms']} | {'✓' if r['passed'] else '✗'} |")
    s = report["summary"]
    lines += ["", f"Έγγραφα: {s['documents_passed']}/{s['documents_total']} · "
                  f"Σενάρια: {s['scenarios_passed']}/{s['scenarios_total']} · "
                  f"Αποστολές σε μοντέλο: {report['transfers']['calls']}", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--engine", choices=["rules", "llm"], default="rules")
    args = parser.parse_args()
    report = run(args.engine)
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / f"evaluation_{args.engine}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / f"evaluation_{args.engine}.md").write_text(to_markdown(report), encoding="utf-8")
    print(to_markdown(report))
    if report["summary"]["documents_passed"] != report["summary"]["documents_total"] \
            or report["summary"]["scenarios_passed"] != report["summary"]["scenarios_total"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
