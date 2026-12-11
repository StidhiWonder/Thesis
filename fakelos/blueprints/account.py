"""Pages every signed-in user has: notifications and password."""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db, security
from ..services import notifications
from .auth import password_problem

bp = Blueprint("account", __name__, url_prefix="/account")


@bp.route("/notifications")
@security.login_required
def notification_list():
    rows = db.query("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100",
                    [g.user["id"]])
    notifications.mark_all_read(g.user["id"])
    return render_template("account/notifications.html", notifications=rows)


@bp.route("/password", methods=["GET", "POST"])
@security.login_required
def password():
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        problem = password_problem(new)
        if not check_password_hash(g.user["password_hash"], current):
            flash("Ο τρέχων κωδικός δεν είναι σωστός.", "danger")
        elif problem:
            flash(problem, "danger")
        elif new != request.form.get("confirm_password", ""):
            flash("Οι δύο νέοι κωδικοί δεν ταιριάζουν.", "danger")
        elif new == current:
            flash("Ο νέος κωδικός πρέπει να διαφέρει από τον τρέχοντα.", "danger")
        else:
            db.execute("UPDATE users SET password_hash=? WHERE id=?",
                       [generate_password_hash(new), g.user["id"]])
            # Other sessions of the account end; this one continues
            security.log_in(db.query_one("SELECT * FROM users WHERE id=?", [g.user["id"]]))
            flash("Ο κωδικός άλλαξε. Οι υπόλοιπες συνδέσεις του λογαριασμού τερματίστηκαν.", "success")
            return redirect(url_for(security.home_endpoint(g.user["role"])))
    return render_template("account/password.html")
