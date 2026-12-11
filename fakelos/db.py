"""Thin data-access layer over the standard-library ``sqlite3`` module.

One connection is opened per application context and shared by every
query of the request. Work is committed when the context ends without an
error and rolled back otherwise, so a request is a single unit of work.
Long operations (calls to a language model) commit explicitly first, in
order not to keep the database locked while waiting on the network.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from importlib import resources

from flask import current_app, g

SCHEMA_VERSION = 2


def utcnow() -> str:
    """Current UTC time as the ISO string stored in the database."""
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(exc: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is None:
        return
    try:
        if exc is None:
            conn.commit()
        else:
            conn.rollback()
    finally:
        conn.close()


def query(sql: str, params=()) -> list[sqlite3.Row]:
    return get_db().execute(sql, params).fetchall()


def query_one(sql: str, params=()) -> sqlite3.Row | None:
    return get_db().execute(sql, params).fetchone()


def scalar(sql: str, params=()):
    row = get_db().execute(sql, params).fetchone()
    return row[0] if row else None


def execute(sql: str, params=()) -> sqlite3.Cursor:
    """Run a statement and return the cursor (``lastrowid`` / ``rowcount``)."""
    return get_db().execute(sql, params)


def commit() -> None:
    get_db().commit()


def ensure_schema() -> None:
    """Create the tables on first start (idempotent).

    ``PRAGMA user_version`` records the schema version so that future
    releases can migrate an existing database step by step.
    """
    conn = get_db()
    schema = resources.files("fakelos").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.commit()


def init_app(app) -> None:
    app.teardown_appcontext(close_db)
