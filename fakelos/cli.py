"""Command-line tasks: ``flask init-db``, ``flask seed-demo``,
``flask create-admin`` and ``flask purge-expired``."""
from __future__ import annotations

import os
from pathlib import Path

import click
from flask import current_app
from werkzeug.security import generate_password_hash

from . import db
from .services import privacy


@click.command("init-db")
def init_db_command() -> None:
    """Create the database tables (safe to run again)."""
    db.ensure_schema()
    click.echo(f"Η βάση είναι έτοιμη: {current_app.config['DATABASE']}")


@click.command("create-admin")
@click.option("--email", prompt=True)
@click.option("--first-name", prompt="Όνομα")
@click.option("--last-name", prompt="Επώνυμο")
@click.password_option("--password", prompt="Κωδικός")
def create_admin_command(email: str, first_name: str, last_name: str, password: str) -> None:
    """Create a secretariat (administrator) account."""
    from .blueprints.auth import password_problem
    problem = password_problem(password)
    if problem:
        raise click.ClickException(problem)
    if db.query_one("SELECT id FROM users WHERE email=?", [email.strip().lower()]):
        raise click.ClickException("Υπάρχει ήδη λογαριασμός με αυτό το email.")
    db.execute("INSERT INTO users (email, password_hash, first_name, last_name, role, created_at) "
               "VALUES (?,?,?,?, 'admin', ?)",
               [email.strip().lower(), generate_password_hash(password), first_name.strip(),
                last_name.strip(), db.utcnow()])
    click.echo("Ο λογαριασμός γραμματείας δημιουργήθηκε.")


@click.command("seed-demo")
@click.option("--reset", is_flag=True, help="Διαγράφει πρώτα τη βάση και τα αρχεία.")
@click.option("--samples", type=click.Path(file_okay=False), default=None,
              help="Φάκελος με τα δείγματα εγγράφων (προεπιλογή: sample_documents/).")
def seed_demo_command(reset: bool, samples: str | None) -> None:
    """Fill the database with fictional programmes, users and applications."""
    from . import seed
    if reset:
        db.close_db()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(current_app.config["DATABASE"] + suffix)
            except OSError:
                pass
        for name in os.listdir(current_app.config["UPLOAD_FOLDER"]):
            os.remove(os.path.join(current_app.config["UPLOAD_FOLDER"], name))
        db.ensure_schema()
    if db.scalar("SELECT COUNT(*) FROM users"):
        raise click.ClickException("Η βάση έχει ήδη δεδομένα. Χρησιμοποιήστε --reset για νέα αρχή.")
    folder = Path(samples) if samples else Path(current_app.root_path).parent / "sample_documents"
    # The services build links for notifications, which needs a request context
    with current_app.test_request_context():
        summary = seed.run(folder)
    db.commit()
    click.echo(f"Δημιουργήθηκαν {summary['programs']} προγράμματα, {summary['users']} χρήστες "
               f"και {summary['applications']} αιτήσεις.")
    click.echo("Λογαριασμοί επίδειξης (κωδικοί μόνο για τοπική χρήση):")
    for role, email, password in seed.DEMO_ACCOUNTS:
        click.echo(f"  {role:<12} {email:<24} {password}")


@click.command("purge-expired")
def purge_expired_command() -> None:
    """Erase personal data of closed applications past the retention period."""
    count = privacy.purge_expired(current_app.config["RETENTION_MONTHS"])
    click.echo(f"Διαγράφηκαν τα προσωπικά δεδομένα {count} αιτήσεων.")


def init_app(app) -> None:
    for command in (init_db_command, create_admin_command, seed_demo_command, purge_expired_command):
        app.cli.add_command(command)
