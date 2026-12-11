"""Domain vocabulary: application states, allowed transitions, document
types and the defaults a new programme starts with."""
from __future__ import annotations

# --- application life-cycle -------------------------------------------
# code -> (Greek label, visual tone)
STATUS_LABELS: dict[str, tuple[str, str]] = {
    "DRAFT": ("Πρόχειρη", "draft"),
    "SUBMITTED": ("Υποβλήθηκε", "info"),
    "AI_CHECKING": ("Σε αυτόματο έλεγχο", "info"),
    "COMPLETE": ("Πλήρης", "ok"),
    "INCOMPLETE": ("Ελλιπής", "bad"),
    "UNDER_EVALUATION": ("Υπό αξιολόγηση", "info"),
    "EVALUATED": ("Αξιολογήθηκε", "info"),
    "INTERVIEW_REQUIRED": ("Αναμένεται κράτηση συνέντευξης", "warn"),
    "INTERVIEW_SCHEDULED": ("Συνέντευξη προγραμματισμένη", "info"),
    "INTERVIEWED": ("Συνέντευξη ολοκληρώθηκε", "info"),
    "ACCEPTED": ("Έγινε δεκτή", "ok"),
    "REJECTED": ("Απορρίφθηκε", "bad"),
}

# Every transition the workflow allows. Anything else is refused by
# ``services.workflow.change_status``.
TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"SUBMITTED"},
    "SUBMITTED": {"AI_CHECKING"},
    "AI_CHECKING": {"COMPLETE", "INCOMPLETE"},
    "INCOMPLETE": {"DRAFT", "AI_CHECKING", "COMPLETE", "REJECTED"},
    "COMPLETE": {"UNDER_EVALUATION", "AI_CHECKING", "INCOMPLETE", "EVALUATED", "REJECTED"},
    "UNDER_EVALUATION": {"EVALUATED", "REJECTED"},
    "EVALUATED": {"INTERVIEW_REQUIRED", "ACCEPTED", "REJECTED"},
    "INTERVIEW_REQUIRED": {"INTERVIEW_SCHEDULED", "REJECTED"},
    "INTERVIEW_SCHEDULED": {"INTERVIEWED", "INTERVIEW_REQUIRED", "REJECTED"},
    "INTERVIEWED": {"ACCEPTED", "REJECTED"},
    "ACCEPTED": set(),
    "REJECTED": set(),
}

# Transitions an administrator may trigger by hand from the dossier page.
# The remaining ones happen only as a consequence of an action (submitting,
# evaluating, booking a slot) so that the history always has a cause.
ADMIN_MANUAL: dict[str, set[str]] = {
    "INCOMPLETE": {"COMPLETE", "REJECTED"},
    "COMPLETE": {"INCOMPLETE", "REJECTED"},
    "UNDER_EVALUATION": {"REJECTED"},
    "EVALUATED": {"INTERVIEW_REQUIRED", "ACCEPTED", "REJECTED"},
    "INTERVIEW_REQUIRED": {"REJECTED"},
    "INTERVIEW_SCHEDULED": {"REJECTED"},
    "INTERVIEWED": {"ACCEPTED", "REJECTED"},
}

EDITABLE_STATUSES = {"DRAFT"}
FINAL_STATUSES = {"ACCEPTED", "REJECTED"}
AI_RERUN_STATUSES = {"INCOMPLETE", "COMPLETE"}
# Evaluators may score a dossier from the moment it is complete until the
# final decision, so that several evaluators can contribute.
EVALUABLE_STATUSES = {"COMPLETE", "UNDER_EVALUATION", "EVALUATED", "INTERVIEW_REQUIRED",
                      "INTERVIEW_SCHEDULED", "INTERVIEWED"}
# States in which evaluators and the committee may open the dossier files
STAFF_VISIBLE_STATUSES = set(STATUS_LABELS) - {"DRAFT"}

# The milestones shown on the applicant's progress track
TRACK = [
    ("SUBMITTED", "Υποβολή"),
    ("COMPLETE", "Έλεγχος πληρότητας"),
    ("EVALUATED", "Αξιολόγηση"),
    ("INTERVIEWED", "Συνέντευξη"),
    ("ACCEPTED", "Απόφαση"),
]
STATUS_ORDER = ["DRAFT", "SUBMITTED", "AI_CHECKING", "INCOMPLETE", "COMPLETE",
                "UNDER_EVALUATION", "EVALUATED", "INTERVIEW_REQUIRED",
                "INTERVIEW_SCHEDULED", "INTERVIEWED", "ACCEPTED", "REJECTED"]

# --- documents ---------------------------------------------------------
DOC_TYPE_LABELS: dict[str, str] = {
    "degree": "Αντίγραφο πτυχίου",
    "transcript": "Αναλυτική βαθμολογία",
    "cv": "Βιογραφικό σημείωμα",
    "recommendation": "Συστατική επιστολή",
    "motivation": "Επιστολή κινήτρων",
    "declaration": "Υπεύθυνη δήλωση",
    "language": "Πιστοποιητικό γλωσσομάθειας",
    "portfolio": "Portfolio έργων",
    "work_proof": "Βεβαίωση προϋπηρεσίας",
}

DOC_STATUS_LABELS: dict[str, tuple[str, str]] = {
    "pending": ("Δεν έχει ελεγχθεί", "draft"),
    "valid": ("Επαληθεύτηκε", "ok"),
    "mismatch": ("Ασυμφωνία", "bad"),
    "unreadable": ("Χρειάζεται έλεγχο από τη γραμματεία", "warn"),
    "error": ("Ο έλεγχος δεν ολοκληρώθηκε", "warn"),
}

# Leading bytes that identify each accepted file format
FILE_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "docx": (b"PK\x03\x04",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
}

# --- application form ---------------------------------------------------
# Fields an administrator can mark as mandatory for a programme
ALL_FIELDS: dict[str, str] = {
    "program_id": "Πρόγραμμα σπουδών",
    "phone": "Τηλέφωνο",
    "date_of_birth": "Ημερομηνία γέννησης",
    "nationality": "Υπηκοότητα",
    "address": "Διεύθυνση",
    "id_number": "Αριθμός ταυτότητας",
    "institution": "Ίδρυμα σπουδών",
    "degree_title": "Τίτλος πτυχίου",
    "gpa": "Βαθμός πτυχίου",
    "graduation_year": "Έτος αποφοίτησης",
    "english_level": "Επίπεδο αγγλικών",
    "work_experience": "Επαγγελματική εμπειρία",
}
DEFAULT_REQUIRED_FIELDS = ["program_id", "phone", "institution", "degree_title", "gpa"]

ENGLISH_LEVELS = ["B1", "B2", "C1", "C2", "Μητρική γλώσσα"]

# Documents a new programme starts with; the administrator edits the list.
# (code, label, required, check content, check holder identity, what it must contain)
DEFAULT_PROGRAM_DOCS: list[tuple[str, str, int, int, int, str]] = [
    ("degree", "Αντίγραφο πτυχίου", 1, 1, 1,
     "Επίσημο αντίγραφο πτυχίου ΑΕΙ ή ΤΕΙ, με το ίδρυμα, το τμήμα, τον τίτλο σπουδών, "
     "τον βαθμό και το έτος αποφοίτησης. Δεν γίνονται δεκτά πιστοποιητικά ΙΕΚ, ΚΕΚ, "
     "ΕΠΑΛ, σεμιναρίων ή κολλεγίων χωρίς αναγνώριση."),
    ("transcript", "Αναλυτική βαθμολογία", 1, 1, 1,
     "Αναλυτική βαθμολογία μαθημάτων από το ίδρυμα, με τον τελικό βαθμό πτυχίου."),
    ("cv", "Βιογραφικό σημείωμα", 1, 1, 1,
     "Βιογραφικό σημείωμα του υποψηφίου με σπουδές και εμπειρία."),
    ("motivation", "Επιστολή κινήτρων", 1, 1, 1,
     "Επιστολή στην οποία ο υποψήφιος εξηγεί γιατί επιθυμεί να παρακολουθήσει το πρόγραμμα."),
    ("declaration", "Υπεύθυνη δήλωση", 1, 1, 1,
     "Υπεύθυνη δήλωση του Ν. 1599/1986 (ή μέσω gov.gr), συμπληρωμένη και υπογεγραμμένη "
     "από τον ίδιο τον υποψήφιο. Τα στοιχεία του δηλούντος πρέπει να ταυτίζονται με "
     "τα στοιχεία της αίτησης."),
    ("recommendation", "Συστατική επιστολή", 0, 1, 0,
     "Συστατική επιστολή υπογεγραμμένη από καθηγητή ή εργοδότη. Ο συντάκτης είναι "
     "τρίτο πρόσωπο, αναφέρεται όμως στον υποψήφιο."),
    ("language", "Πιστοποιητικό γλωσσομάθειας", 0, 1, 1,
     "Πιστοποιητικό γλωσσομάθειας (IELTS, TOEFL, Cambridge κ.λπ.) στο όνομα του υποψηφίου, "
     "με το επίπεδο ή τη βαθμολογία."),
]

ROLE_LABELS = {"applicant": "Υποψήφιος", "evaluator": "Αξιολογητής", "admin": "Γραμματεία"}

INTERVIEW_STATUS_LABELS = {
    "pending": ("Αναμένεται κράτηση", "warn"),
    "confirmed": ("Κλεισμένη", "info"),
    "completed": ("Ολοκληρώθηκε", "ok"),
    "cancelled": ("Ακυρώθηκε", "bad"),
}

PRIVACY_KIND_LABELS = {"correction": "Διόρθωση στοιχείων (άρθρο 16)",
                       "deletion": "Διαγραφή δεδομένων (άρθρο 17)"}
PRIVACY_STATUS_LABELS = {"pending": ("Εκκρεμεί", "warn"), "approved": ("Εγκρίθηκε", "ok"),
                         "rejected": ("Απορρίφθηκε", "bad")}

AUDIT_LABELS = {
    "consent_given": "Συγκατάθεση",
    "consent_revoked": "Ανάκληση συγκατάθεσης",
    "data_export": "Εξαγωγή δεδομένων",
    "correction_requested": "Αίτημα διόρθωσης",
    "deletion_requested": "Αίτημα διαγραφής",
    "request_approved": "Έγκριση αιτήματος",
    "request_rejected": "Απόρριψη αιτήματος",
    "data_erased": "Διαγραφή δεδομένων",
    "document_viewed": "Προβολή εγγράφου από προσωπικό",
    "retention_purge": "Διαγραφή λόγω λήξης διατήρησης",
}
