"""Regenerates sample 00: a document that is plainly not a supporting
document (an invented electricity bill), used to show a rejection.

Usage: python scripts/make_wrong_document.py   (needs ``reportlab``)
"""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
OUT = Path(__file__).resolve().parent.parent / "sample_documents" / "00_ΛΑΘΟΣ_Logariasmos_Revmatos.pdf"

LINES = [
    (14, "ΠΑΡΟΧΟΣ ΗΛΕΚΤΡΙΚΗΣ ΕΝΕΡΓΕΙΑΣ «ΦΩΣ Α.Ε.» — ΛΟΓΑΡΙΑΣΜΟΣ ΡΕΥΜΑΤΟΣ"),
    (10, "Αριθμός παροχής: 1 23456789-01"),
    (10, "Περίοδος κατανάλωσης: 01/03/2026 – 30/04/2026"),
    (10, "Διεύθυνση ακινήτου: Οδός Παραδείγματος 12, 185 34 Πειραιάς"),
    (10, "Κατανάλωση: 412 kWh · Χρέωση ενέργειας: 61,80 € · Ρυθμιζόμενες χρεώσεις: 18,20 €"),
    (10, "Δημοτικά τέλη και ΕΡΤ: 7,50 €"),
    (12, "ΣΥΝΟΛΙΚΟ ΠΟΣΟ ΠΛΗΡΩΜΗΣ: 87,50 €"),
    (10, "Καταληκτική ημερομηνία πληρωμής: 15/05/2026"),
    (10, "Εξοφλήστε εγκαίρως για να αποφύγετε τη διακοπή ηλεκτροδότησης."),
]


def main() -> None:
    pdfmetrics.registerFont(TTFont("DejaVu", FONT))
    page = canvas.Canvas(str(OUT), pagesize=A4)
    page.setTitle("Δείγμα: λογαριασμός ρεύματος")
    width, height = A4
    page.setFont("DejaVu", 7)
    page.setFillGray(0.55)
    page.drawCentredString(width / 2, height - 30,
                           "ΔΕΙΓΜΑ ΓΙΑ ΕΠΙΔΕΙΞΗ ΛΟΓΙΣΜΙΚΟΥ — ΔΕΝ ΑΠΟΤΕΛΕΙ ΕΠΙΣΗΜΟ ΕΓΓΡΑΦΟ")
    page.drawCentredString(width / 2, 30, "Πλασματικό έγγραφο — δημιουργήθηκε για δοκιμή του "
                                          "συστήματος διαχείρισης αιτήσεων.")
    page.setFillGray(0)
    y = height - 80
    for size, text in LINES:
        page.setFont("DejaVu", size)
        page.drawString(60, y, text)
        y -= size + 14
    page.save()
    print(OUT)


if __name__ == "__main__":
    main()
