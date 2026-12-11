"""Error pages. Failures are logged; the user never sees a stack trace."""
from __future__ import annotations

from flask import render_template
from werkzeug.exceptions import HTTPException

MESSAGES = {
    400: ("Το αίτημα δεν ήταν έγκυρο",
          "Η φόρμα έληξε ή στάλθηκε ελλιπής. Ανανεώστε τη σελίδα και δοκιμάστε ξανά."),
    403: ("Δεν έχετε πρόσβαση σε αυτή τη σελίδα",
          "Η σελίδα ανήκει σε άλλον ρόλο ή σε άλλον χρήστη."),
    404: ("Η σελίδα δεν βρέθηκε", "Ο σύνδεσμος είναι λανθασμένος ή το περιεχόμενο έχει αφαιρεθεί."),
    405: ("Η ενέργεια δεν επιτρέπεται", "Επιστρέψτε στην προηγούμενη σελίδα και δοκιμάστε ξανά."),
    413: ("Το αρχείο είναι πολύ μεγάλο", "Το μέγιστο μέγεθος είναι 10 MB ανά αρχείο."),
    500: ("Κάτι πήγε στραβά από τη δική μας πλευρά",
          "Το σφάλμα καταγράφηκε. Δοκιμάστε ξανά σε λίγο."),
}


def init_app(app) -> None:
    @app.errorhandler(HTTPException)
    def handle_http(error: HTTPException):
        code = error.code or 500
        title, text = MESSAGES.get(code, MESSAGES[500])
        if code == 400 and error.description and "φόρμα" in str(error.description):
            text = str(error.description)
        return render_template("error.html", code=code, title=title, text=text), code

    @app.errorhandler(Exception)
    def handle_unexpected(error: Exception):
        app.logger.exception("Unhandled error: %s", error)
        title, text = MESSAGES[500]
        return render_template("error.html", code=500, title=title, text=text), 500
