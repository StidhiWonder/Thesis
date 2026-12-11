"""Greek-aware text normalisation and name matching.

Official documents write names in their formal form and in whatever
grammatical case the sentence needs («του Ιωάννη Παπαδόπουλου»), while an
account may say «Γιάννης Παπαδόπουλος». The helpers here make those
compare equal without confusing two different people.
"""
from __future__ import annotations

import re

_ACCENTS = str.maketrans("άέήίόύώϊϋΐΰς", "αεηιουωιυιυσ")

# Formal / everyday forms of common given names
NAME_VARIANTS = [
    {"ιωάννης", "γιάννης"}, {"κωνσταντίνος", "κώστας", "ντίνος"},
    {"δημήτριος", "δημήτρης", "μίμης"}, {"βασίλειος", "βασίλης"},
    {"νικόλαος", "νίκος"}, {"εμμανουήλ", "μανώλης"},
    {"αθανάσιος", "θανάσης", "σάκης"}, {"παναγιώτης", "πάνος", "τάκης"},
    {"ευάγγελος", "βαγγέλης"}, {"σπυρίδων", "σπύρος"},
    {"χρήστος", "χρίστος"}, {"γεώργιος", "γιώργος"},
    {"ελευθέριος", "λευτέρης"}, {"αναστάσιος", "τάσος"},
    {"μιχαήλ", "μιχάλης"}, {"αντώνιος", "αντώνης"}, {"θεόδωρος", "θοδωρής"},
    {"ελένη", "λένα"}, {"αικατερίνη", "κατερίνα"}, {"παρασκευή", "βούλα", "εύη"},
    {"ευαγγελία", "εβελίνα", "λία"}, {"βασιλική", "βίκυ"},
    {"μαρία", "μαριώ"}, {"αναστασία", "νατάσα"}, {"δέσποινα", "πέπη"},
    {"κωνσταντίνα", "ντίνα"}, {"γεωργία", "γωγώ"},
]

_CASE_ENDINGS = ("ουσ", "ου", "ον", "οσ", "ησ", "ασ", "εσ", "ων", "α", "η", "ο", "ι", "σ")
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def normalize(text: str | None) -> str:
    """Lower-case without accents; final sigma becomes a plain sigma.

    Both sides of every comparison must pass through this function.
    """
    return (text or "").lower().translate(_ACCENTS)


def flatten(text: str | None) -> str:
    """Normalise and drop dots, spaces and dashes, so «Ι.Ε.Κ.» equals «ΙΕΚ»."""
    return re.sub(r"[.\s\-_/]+", "", normalize(text))


def contains(text_norm: str, text_flat: str, needle: str) -> bool:
    """Keyword search that tolerates accents, case and dotted abbreviations."""
    if normalize(needle) in text_norm:
        return True
    flat = flatten(needle)
    return bool(flat) and flat in text_flat


def name_stem(word: str) -> str:
    """Strip the usual case endings: Παπαδόπουλος / Παπαδόπουλου / Παπαδόπουλο."""
    stem = normalize(word).strip()
    for ending in _CASE_ENDINGS:
        if len(stem) - len(ending) >= 4 and stem.endswith(ending):
            return stem[:-len(ending)]
    return stem


_VARIANTS_NORM = [{normalize(v) for v in group} for group in NAME_VARIANTS]
_VARIANT_STEMS = [{name_stem(v) for v in group} for group in NAME_VARIANTS]


def given_name_stems(first_name: str) -> set[str]:
    """Stems of a given name together with its known variants."""
    stem = name_stem(first_name)
    stems = {stem}
    for group, group_stems in zip(_VARIANTS_NORM, _VARIANT_STEMS):
        if normalize(first_name) in group or stem in group_stems:
            stems |= group_stems
    return stems


def word_stems(text: str) -> set[str]:
    return {name_stem(word) for word in _WORD_RE.findall(text or "")}


def name_in_text(first_name: str, last_name: str, text: str) -> tuple[bool, bool]:
    """Return ``(surname found, given name found)`` for a document's text."""
    stems = word_stems(text)
    return name_stem(last_name) in stems, bool(given_name_stems(first_name) & stems)


_PATRONYMIC_MARKERS = {"του", "της", "το", "son", "of"}


def same_person(first_name: str, last_name: str, found_name: str) -> tuple[bool, str]:
    """Compare the applicant with the holder name found in a document.

    Returns ``(same, note)``. The surname must match. A given name that is
    a known variant (Γιάννης / Ιωάννης) or only an initial is accepted; a
    clearly different given name means a different person, even with the
    same surname (a relative's document, for example).
    """
    if not found_name or not (first_name or last_name):
        return True, ""
    declared = f"{first_name} {last_name}".strip()
    different = (f"Το έγγραφο ανήκει στον/στην «{found_name.strip()}», ενώ η αίτηση "
                 f"έχει υποβληθεί από τον/την «{declared}».")
    words = [normalize(word) for word in _WORD_RE.findall(found_name)]
    surname = name_stem(last_name)
    if surname not in {name_stem(word) for word in words}:
        return False, different

    # Words that could be the holder's given name: not the surname, and not
    # the father's name that follows «του» in Greek certificates.
    candidates, skip = [], False
    for word in words:
        if skip:
            skip = False
            continue
        if word in _PATRONYMIC_MARKERS:
            skip = True
            continue
        if name_stem(word) != surname:
            candidates.append(word)
    if not candidates:
        return True, "Στο έγγραφο αναγράφεται μόνο το επώνυμο του κατόχου."
    accepted = given_name_stems(first_name)
    if any(name_stem(word) in accepted for word in candidates):
        return True, ""
    initials = {stem[0] for stem in accepted if stem}
    if all(len(word) <= 2 for word in candidates) and any(word[0] in initials for word in candidates):
        return True, "Στο έγγραφο το μικρό όνομα αναγράφεται μόνο με το αρχικό του."
    return False, different
