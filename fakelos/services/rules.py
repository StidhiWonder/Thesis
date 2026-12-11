"""Deterministic document checks.

Two things live here:

* the *hard rules* that are always enforced in code, whichever engine read
  the document — the holder must be the applicant, and a degree must come
  from a university-level institution;
* the *rule-based engine* that judges a document from keywords and
  cross-checks when no language model is configured. Nothing leaves the
  server in that mode.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .identity import contains, flatten, name_in_text, normalize, same_person

# Issuer categories the model is asked to choose from
NON_TERTIARY_CATEGORIES = {"ΙΕΚ", "ΚΕΚ", "ΕΠΑΛ", "ΛΥΚΕΙΟ", "ΣΕΜΙΝΑΡΙΟ", "ΚΟΛΛΕΓΙΟ", "ΚΔΒΜ"}
DEGREE_TYPES = {"degree", "transcript"}

# Wording that identifies a non-university issuer, with the label shown to the reader
_NON_TERTIARY_TERMS = {
    "ινστιτούτο επαγγελματικής κατάρτισης": "ΙΕΚ", "ιεκ": "ΙΕΚ",
    "επαγγελματικής κατάρτισης": "ΙΕΚ", "κεκ": "ΚΕΚ",
    "κέντρο διά βίου μάθησης": "ΚΔΒΜ", "επαγγελματικό λύκειο": "ΕΠΑΛ", "επαλ": "ΕΠΑΛ",
    "απολυτήριο λυκείου": "Λύκειο", "κολλέγιο": "Κολλέγιο", "κολέγιο": "Κολλέγιο",
}
# Only strong issuer wording counts as university-level. Abbreviations such
# as «ΑΕΙ» also appear in explanatory notes of documents that are not degrees.
_TERTIARY_TERMS = ["πανεπιστήμ", "πολυτεχνεί", "university", "polytechnic",
                   "ανώτατο εκπαιδευτικό ίδρυμα", "τεχνολογικό εκπαιδευτικό ίδρυμα"]

_KEYWORDS = {
    "degree": ["πτυχί", "δίπλωμα", "διπλωματούχ", "diploma", "degree", "bachelor"],
    "transcript": ["αναλυτικ", "βαθμολογ", "transcript", "grades"],
    "cv": ["βιογραφικ", "curriculum", "vitae", "resume", "εμπειρία", "δεξιότητ"],
    "motivation": ["κινήτρ", "motivation", "statement of purpose", "personal statement"],
    "recommendation": ["συστατικ", "συστήνω", "recommend", "reference"],
    "declaration": ["υπεύθυνη δήλωση", "υπεύθυνης δήλωσης", "1599/1986", "δηλώνω υπεύθυνα",
                    "με ατομική μου ευθύνη", "solemn declaration"],
    "language": ["ielts", "toefl", "cambridge", "γλωσσομάθει", "proficiency", "michigan",
                 "ecpe"],
}
# How each built-in type announces itself in its heading. The earliest
# heading found in a file tells what the file actually is.
_TITLES = {
    "degree": ["πτυχίο", "δίπλωμα", "πιστοποιητικό σπουδών", "bachelor", "degree certificate",
               "βεβαίωση επαγγελματικής κατάρτισης", "δίπλωμα επαγγελματικής"],
    "transcript": ["αναλυτική βαθμολογία", "αναλυτικής βαθμολογίας", "transcript of records",
                   "academic transcript"],
    "cv": ["βιογραφικό", "curriculum vitae", "résumé", "resume"],
    "motivation": ["επιστολή κινήτρων", "επιστολή εκδήλωσης ενδιαφέροντος", "motivation letter",
                   "letter of motivation", "statement of purpose", "personal statement"],
    "recommendation": ["συστατική επιστολή", "letter of recommendation", "recommendation letter",
                       "reference letter"],
    "declaration": ["υπεύθυνη δήλωση", "solemn declaration"],
    "language": ["ielts", "toefl", "certificate of proficiency", "cambridge english",
                 "πιστοποιητικό γλωσσομάθειας", "κρατικό πιστοποιητικό γλωσσομάθειας"],
}
# Words of an institution's name that do not tell institutions apart
_GENERIC_INSTITUTION_WORDS = {"πανεπιστημιο", "πανεπιστημιου", "πολυτεχνειο", "εθνικο", "και",
                              "τμημα", "σχολη", "ιδρυμα", "ανωτατο", "university", "of", "the",
                              "technical", "national", "τει", "αει"}
_STOPWORDS = {"και", "του", "της", "των", "από", "για", "στο", "στη", "στον", "στην", "που",
              "the", "and", "for", "with", "αντίγραφο", "έγγραφο", "πιστοποιητικό", "βεβαίωση"}


@dataclass
class Verdict:
    status: str                      # valid | mismatch | unreadable | error
    comment: str
    confidence: float | None = None
    extracted: dict | None = None
    engine: str = "rules"            # rules | llm


@dataclass
class DocumentContext:
    """Everything a check needs to know about one uploaded document."""
    doc_type: str
    label: str
    expected: str = ""
    verify_identity: bool = True
    requires_tertiary: bool = True
    first_name: str = ""
    last_name: str = ""
    institution: str | None = None
    degree_title: str | None = None
    gpa: float | None = None
    graduation_year: int | None = None
    filename: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def applicant_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


def label_keywords(label: str) -> list[str]:
    """Search stems derived from a document's label.

    Lets the rule-based engine handle document types the administrator
    invented («Portfolio έργων», «Βεβαίωση προϋπηρεσίας») without code.
    """
    stems = []
    for word in re.findall(r"[^\W\d_]{4,}", normalize(label)):
        if word not in {normalize(s) for s in _STOPWORDS}:
            stems.append(word[:6])
    return stems


def detected_type(text: str) -> str | None:
    """Built-in document type whose heading appears first in ``text``."""
    text_norm = normalize(text)
    best: tuple[int, str] | None = None
    for doc_type, titles in _TITLES.items():
        for title in titles:
            position = text_norm.find(normalize(title))
            if position != -1 and (best is None or position < best[0]):
                best = (position, doc_type)
    return best[1] if best else None


def institution_matches(declared: str, text_norm: str) -> bool:
    """True when the distinctive words of the declared institution occur in
    the text («Πανεπιστήμιο Πατρών» is recognised by «Πατρών», not by the
    word every university shares)."""
    words = [word for word in re.findall(r"[^\W\d_]{3,}", normalize(declared))
             if word not in _GENERIC_INSTITUTION_WORDS]
    if not words:
        return normalize(declared) in text_norm
    return all(word[:5] in text_norm for word in words)


def non_tertiary_issuer(text: str) -> str | None:
    """Label of a non-university issuer found in ``text`` (``None`` if none,
    or if strong university wording is present as well)."""
    text_norm, text_flat = normalize(text), flatten(text)
    found = [label for term, label in _NON_TERTIARY_TERMS.items()
             if contains(text_norm, text_flat, term)]
    if not found:
        return None
    if any(contains(text_norm, text_flat, term) for term in _TERTIARY_TERMS):
        return None
    return found[0]


def apply_hard_rules(ctx: DocumentContext, extracted: dict) -> tuple[str | None, list[str]]:
    """Enforce the two rules that never depend on a model's judgement.

    Returns ``(rejection comment or None, notes that do not reject)``.
    """
    notes: list[str] = []
    holder = (extracted.get("holder_name") or "").strip()
    if ctx.verify_identity and holder:
        same, note = same_person(ctx.first_name, ctx.last_name, holder)
        if not same:
            return f"Το έγγραφο δεν ανήκει στον υποψήφιο. {note}", notes
        if note:
            notes.append(note)

    category = (extracted.get("institution_category") or "").strip().upper()
    if ctx.doc_type in DEGREE_TYPES and ctx.requires_tertiary and category in NON_TERTIARY_CATEGORIES:
        return (f"Μη αποδεκτός τίτλος σπουδών. Ο εκδότης είναι {category} και όχι ίδρυμα "
                f"τριτοβάθμιας εκπαίδευσης (ΑΕΙ/ΤΕΙ)."), notes
    return None, notes


def rule_based_verdict(ctx: DocumentContext, text: str) -> Verdict:
    """Judge a document without a language model."""
    text_norm, text_flat = normalize(text), flatten(text)
    extracted: dict = {}

    # 1. Level of the issuing institution, for degrees
    if ctx.doc_type in DEGREE_TYPES and ctx.requires_tertiary:
        issuer = non_tertiary_issuer(text)
        if issuer:
            extracted["institution_category"] = issuer.upper()
            return Verdict("mismatch",
                           f"Μη αποδεκτός τίτλος σπουδών. Ο τίτλος προέρχεται από {issuer} και όχι "
                           f"από ίδρυμα τριτοβάθμιας εκπαίδευσης (ΑΕΙ/ΤΕΙ).", 0.7, extracted)

    # 2. Is it the requested kind of document?
    # Built-in types are recognised by their heading, so that a CV which
    # mentions a degree is not taken for the degree itself. Types the
    # administrator added are recognised by the words of their own label.
    builtin = ctx.doc_type in _KEYWORDS
    looks_like = detected_type(text)
    if builtin and looks_like and looks_like != ctx.doc_type \
            and not {looks_like, ctx.doc_type} <= DEGREE_TYPES:
        return Verdict("mismatch",
                       f"Το αρχείο δεν φαίνεται να είναι «{ctx.label}»: η επικεφαλίδα του "
                       f"αντιστοιχεί σε άλλο είδος εγγράφου.", 0.6, extracted)
    keywords = _KEYWORDS.get(ctx.doc_type) or label_keywords(ctx.label)
    if not any(contains(text_norm, text_flat, keyword) for keyword in keywords):
        return Verdict("mismatch",
                       f"Το αρχείο δεν φαίνεται να είναι «{ctx.label}»: δεν βρέθηκαν οι "
                       f"χαρακτηριστικοί όροι αυτού του εγγράφου.", 0.5, extracted)

    # 3. Holder: the applicant's surname must appear in the document
    given_missing = False
    if ctx.verify_identity and ctx.last_name:
        surname_found, given_found = name_in_text(ctx.first_name, ctx.last_name, text)
        extracted["holder_name_found"] = surname_found
        if not surname_found:
            return Verdict("mismatch",
                           f"Το ονοματεπώνυμο «{ctx.applicant_name}» δεν εντοπίστηκε στο έγγραφο· "
                           f"ενδέχεται να ανήκει σε άλλο πρόσωπο.", 0.6, extracted)
        given_missing = not given_found

    # 4. Declared details must appear in degrees and transcripts
    problems = []
    if ctx.doc_type in DEGREE_TYPES:
        if ctx.institution and not institution_matches(ctx.institution, text_norm):
            problems.append(f"το ίδρυμα «{ctx.institution}» δεν εντοπίστηκε")
        if ctx.graduation_year and str(ctx.graduation_year) not in text_norm:
            problems.append(f"το έτος αποφοίτησης {ctx.graduation_year} δεν εντοπίστηκε")
        if ctx.gpa is not None:
            forms = {f"{ctx.gpa:.1f}", f"{ctx.gpa:.2f}", f"{ctx.gpa:g}"}
            forms |= {form.replace(".", ",") for form in forms}
            if not any(form in text_norm for form in forms):
                problems.append(f"ο βαθμός {f'{ctx.gpa:g}'.replace('.', ',')} δεν εντοπίστηκε")
    if problems:
        return Verdict("mismatch", "Ασυμφωνία με τα δηλωμένα στοιχεία: " + "· ".join(problems) + ".",
                       0.6, extracted)

    if given_missing:
        # Same surname but no trace of the given name: neither accepted nor
        # rejected automatically — a relative's document would look like this.
        return Verdict("unreadable",
                       f"Το επώνυμο ταυτίζεται, αλλά το μικρό όνομα «{ctx.first_name}» δεν εντοπίστηκε "
                       f"στο έγγραφο. Θα ελεγχθεί από τη γραμματεία.", 0.4, extracted)
    return Verdict("valid",
                   "Το έγγραφο είναι του ζητούμενου τύπου και συμφωνεί με τα δηλωμένα στοιχεία.",
                   0.6, extracted)
