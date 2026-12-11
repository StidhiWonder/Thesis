"""Fakelos — intelligent admissions management for postgraduate programmes.

The package follows the application-factory pattern: :func:`create_app`
builds a configured Flask application, wires the database, the security
layer, the template helpers and one blueprint per user role.
"""
from __future__ import annotations

import os

from flask import Flask

from . import cli, db, filters, security
from .config import Config

__version__ = "2.0.0"


def create_app(test_config: dict | None = None) -> Flask:
    """Create and configure the application.

    ``test_config`` overrides any setting; the test-suite uses it to point
    the application at a temporary database and upload folder.
    """
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.from_object(Config)
    Config.init_app(app)
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    security.init_app(app)
    filters.init_app(app)
    cli.init_app(app)

    from .blueprints import account, admin, applicant, auth, evaluator, files

    app.register_blueprint(auth.bp)
    app.register_blueprint(account.bp)
    app.register_blueprint(files.bp)
    app.register_blueprint(applicant.bp)
    app.register_blueprint(evaluator.bp)
    app.register_blueprint(admin.bp)

    from . import errors

    errors.init_app(app)

    # A missing database is created on first start so that `flask run`
    # works out of the box; an existing one is migrated in place.
    with app.app_context():
        db.ensure_schema()

    return app
