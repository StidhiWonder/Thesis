"""Sign-in, registration and sign-out."""
from __future__ import annotations

import re

from flask import (Blueprint, current_app, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db, security
from ..services import audit

bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
# Compared against when the e-mail is unknown, so that the response time
# does not reveal whether an account exists.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def password_problem(password: str) -> str | None:
    if len(password) < 8:
        return "Ο κωδικός πρέπει να έχει τουλάχιστον 8 χαρακτήρες."
    if password.isdigit() or password.isalpha():
        return "Ο κωδικός πρέπει να συνδυάζει γράμματα με αριθμούς ή σύμβολα."
    return None


@bp.route("/")
def index():
    if g.user is None:
        return redirect(url_for("auth.login"))
    return redirect(url_for(security.home_endpoint(g.user["role"])))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for(security.home_endpoint(g.user["role"])))
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if security.login_locked(email):
            flash(f"Πολλές αποτυχημένες προσπάθειες. Δοκιμάστε ξανά σε "
                  f"{current_app.config['LOGIN_LOCK_MINUTES']} λεπτά.", "danger")
            return render_template("auth/login.html", email=email), 429
        user = db.query_one("SELECT * FROM users WHERE email=?", [email])
        valid = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, password)
        if user is None or not valid or not user["is_active"]:
            security.record_login(email, False)
            flash("Λάθος email ή κωδικός.", "danger")
            return render_template("auth/login.html", email=email), 401
        security.record_login(email, True)
        security.log_in(user)
        target = security.safe_next(request.args.get("next"))
        return redirect(target or url_for(security.home_endpoint(user["role"])))
    return render_template("auth/login.html", email=email)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for(security.home_endpoint(g.user["role"])))
    form = {key: request.form.get(key, "").strip() for key in ("first_name", "last_name", "email")}
    if request.method == "POST":
        form["email"] = form["email"].lower()
        password = request.form.get("password", "")
        errors = []
        if not form["first_name"] or not form["last_name"]:
            errors.append("Συμπληρώστε όνομα και επώνυμο.")
        if not EMAIL_RE.match(form["email"]):
            errors.append("Δώστε έγκυρη διεύθυνση email.")
        problem = password_problem(password)
        if problem:
            errors.append(problem)
        if password != request.form.get("password_confirm", ""):
            errors.append("Οι δύο κωδικοί δεν ταιριάζουν.")
        if not request.form.get("gdpr_consent"):
            errors.append("Για τη δημιουργία λογαριασμού χρειάζεται η συγκατάθεσή σας "
                          "στην επεξεργασία των δεδομένων.")
        if not errors and db.query_one("SELECT id FROM users WHERE email=?", [form["email"]]):
            errors.append("Υπάρχει ήδη λογαριασμός με αυτό το email.")
        if errors:
            for message in errors:
                flash(message, "danger")
            return render_template("auth/register.html", form=form), 400
        now = db.utcnow()
        user_id = db.execute(
            "INSERT INTO users (email, password_hash, first_name, last_name, role, gdpr_consent, "
            "gdpr_consent_date, created_at) VALUES (?,?,?,?, 'applicant', 1, ?, ?)",
            [form["email"], generate_password_hash(password), form["first_name"],
             form["last_name"], now, now]).lastrowid
        audit.record("consent_given", user_id, "Συγκατάθεση κατά την εγγραφή.", actor_id=user_id)
        security.log_in(db.query_one("SELECT * FROM users WHERE id=?", [user_id]))
        flash("Ο λογαριασμός δημιουργήθηκε. Μπορείτε να ξεκινήσετε την αίτησή σας.", "success")
        return redirect(url_for("applicant.dashboard"))
    return render_template("auth/register.html", form=form)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Αποσυνδεθήκατε.", "info")
    return redirect(url_for("auth.login"))
