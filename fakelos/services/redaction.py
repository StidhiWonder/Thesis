"""Data minimisation before document text is sent to an external model.

Identifiers the model does not need in order to judge a document are
replaced by neutral tags. Names stay, because checking who a document
belongs to is one of the things the model is asked to do.
"""
from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("[IBAN]", re.compile(r"\bGR\d{2}(?:[ ]?\d{4}){5}[ ]?\d{3}\b", re.I)),
    ("[EMAIL]", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("[ΑΜΚΑ]", re.compile(r"(?<!\d)\d{11}(?!\d)")),
    ("[ΤΗΛΕΦΩΝΟ]", re.compile(r"(?<![\d])(?:\+30[ -]?)?(?:69\d|2\d{2})[ -]?\d{3}[ -]?\d{4}(?!\d)")),
    ("[ΑΦΜ]", re.compile(r"(?<!\d)\d{9}(?!\d)")),
    ("[ΑΔΤ]", re.compile(r"(?<![^\W\d_])[Α-ΩA-Z]{1,2}[ -]?\d{6}(?!\d)")),
]


def redact(text: str) -> tuple[str, int]:
    """Return ``(text with identifiers masked, number of replacements)``."""
    total = 0
    for tag, pattern in _PATTERNS:
        text, count = pattern.subn(tag, text)
        total += count
    return text, total
