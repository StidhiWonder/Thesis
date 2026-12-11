-- Fakelos database schema (SQLite).
-- Timestamps are ISO-8601 strings in UTC. Booleans are 0/1 integers.

CREATE TABLE IF NOT EXISTS users (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    email             TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash     TEXT    NOT NULL,
    first_name        TEXT    NOT NULL,
    last_name         TEXT    NOT NULL,
    role              TEXT    NOT NULL DEFAULT 'applicant'
                              CHECK (role IN ('applicant', 'evaluator', 'admin')),
    is_active         INTEGER NOT NULL DEFAULT 1,
    gdpr_consent      INTEGER NOT NULL DEFAULT 0,
    gdpr_consent_date TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS programs (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    name               TEXT    NOT NULL,
    description        TEXT,
    deadline           TEXT,
    max_positions      INTEGER NOT NULL DEFAULT 40,
    is_active          INTEGER NOT NULL DEFAULT 1,
    -- Evaluation parameters, set by the administrator per programme
    min_gpa            REAL    NOT NULL DEFAULT 5.0,
    requires_interview INTEGER NOT NULL DEFAULT 0,
    requires_tertiary  INTEGER NOT NULL DEFAULT 1,
    required_fields    TEXT,                       -- JSON list of field names
    ai_verify_enabled  INTEGER NOT NULL DEFAULT 1,
    created_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Supporting documents each programme asks for (configured by the admin)
CREATE TABLE IF NOT EXISTS program_documents (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    program_id       INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
    doc_type         TEXT    NOT NULL,
    label            TEXT    NOT NULL,
    is_required      INTEGER NOT NULL DEFAULT 1,
    ai_verify        INTEGER NOT NULL DEFAULT 1,
    verify_identity  INTEGER NOT NULL DEFAULT 1,   -- must belong to the applicant
    expected_content TEXT,                         -- instruction given to the model
    sort_order       INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (program_id, doc_type)
);

CREATE TABLE IF NOT EXISTS applications (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    applicant_id           INTEGER NOT NULL REFERENCES users(id),
    program_id             INTEGER REFERENCES programs(id),
    protocol_no            TEXT UNIQUE,            -- assigned on first submission
    status                 TEXT NOT NULL DEFAULT 'DRAFT',
    phone                  TEXT,
    date_of_birth          TEXT,
    gender                 TEXT,
    address                TEXT,
    nationality            TEXT,
    id_number              TEXT,
    institution            TEXT,
    degree_title           TEXT,
    gpa                    REAL,
    graduation_year        INTEGER,
    english_level          TEXT,
    english_cert           TEXT,
    work_experience        TEXT,
    current_step           INTEGER NOT NULL DEFAULT 1,
    gdpr_consent           INTEGER NOT NULL DEFAULT 0,
    gdpr_consent_date      TEXT,
    data_retention_consent INTEGER NOT NULL DEFAULT 0,
    ai_check_result        TEXT,                   -- JSON report of the last check
    ai_check_date          TEXT,
    decision_note          TEXT,
    created_at             TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at             TEXT NOT NULL DEFAULT (datetime('now')),
    submitted_at           TEXT
);
CREATE INDEX IF NOT EXISTS idx_applications_applicant ON applications(applicant_id);
CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_program ON applications(program_id);

CREATE TABLE IF NOT EXISTS documents (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id    INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    doc_type          TEXT    NOT NULL,
    original_filename TEXT    NOT NULL,
    stored_filename   TEXT    NOT NULL UNIQUE,
    file_size         INTEGER,
    mime_type         TEXT,
    sha256            TEXT,
    ai_status         TEXT    NOT NULL DEFAULT 'pending'
                              CHECK (ai_status IN ('pending', 'valid', 'mismatch', 'unreadable', 'error')),
    ai_comment        TEXT,
    ai_confidence     REAL,
    ai_extracted      TEXT,                        -- JSON: what the engine found
    ai_engine         TEXT,                        -- 'llm' or 'rules'
    ai_checked_at     TEXT,
    uploaded_at       TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_documents_application ON documents(application_id);

CREATE TABLE IF NOT EXISTS evaluations (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id        INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    evaluator_id          INTEGER NOT NULL REFERENCES users(id),
    score_academic        REAL,
    score_research        REAL,
    score_motivation      REAL,
    score_recommendations REAL,
    average_score         REAL,
    comments              TEXT,
    flagged_for_discussion INTEGER NOT NULL DEFAULT 0,
    is_submitted          INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT    NOT NULL DEFAULT (datetime('now')),
    submitted_at          TEXT,
    UNIQUE (application_id, evaluator_id)
);

CREATE TABLE IF NOT EXISTS status_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    old_status     TEXT,
    new_status     TEXT NOT NULL,
    comment        TEXT,
    changed_by     INTEGER REFERENCES users(id),
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_history_application ON status_history(application_id);

CREATE TABLE IF NOT EXISTS interview_slots (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    program_id       INTEGER REFERENCES programs(id) ON DELETE CASCADE,
    slot_date        TEXT    NOT NULL,
    slot_time        TEXT    NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 30,
    location         TEXT,
    max_candidates   INTEGER NOT NULL DEFAULT 1,
    booked_count     INTEGER NOT NULL DEFAULT 0,
    created_by       INTEGER REFERENCES users(id),
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (program_id, slot_date, slot_time, location)
);

CREATE TABLE IF NOT EXISTS interviews (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id   INTEGER NOT NULL UNIQUE REFERENCES applications(id) ON DELETE CASCADE,
    slot_id          INTEGER REFERENCES interview_slots(id) ON DELETE SET NULL,
    scheduled_date   TEXT,
    scheduled_time   TEXT,
    duration_minutes INTEGER NOT NULL DEFAULT 30,
    location         TEXT,
    status           TEXT    NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'confirmed', 'completed', 'cancelled')),
    notes            TEXT,                         -- applicant's note
    evaluator_notes  TEXT,                         -- committee's note
    created_at       TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    title      TEXT    NOT NULL,
    message    TEXT,
    link       TEXT,
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read);

-- Data-subject requests (GDPR art. 15-17) with their outcome
CREATE TABLE IF NOT EXISTS privacy_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    kind        TEXT    NOT NULL CHECK (kind IN ('correction', 'deletion')),
    details     TEXT,
    status      TEXT    NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by  INTEGER REFERENCES users(id),
    decided_at  TEXT,
    reason      TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Accountability log: consents, exports, erasures, staff access to files
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER REFERENCES users(id),        -- data subject
    actor_id   INTEGER REFERENCES users(id),        -- who acted
    action     TEXT    NOT NULL,
    details    TEXT,
    ip_address TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_log(user_id);

-- One row per transmission of document text to an external language model
CREATE TABLE IF NOT EXISTS ai_calls (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id    INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    provider       TEXT    NOT NULL,
    model          TEXT    NOT NULL,
    endpoint_host  TEXT    NOT NULL,
    chars_sent     INTEGER NOT NULL,
    redactions     INTEGER NOT NULL DEFAULT 0,
    outcome        TEXT    NOT NULL,                -- 'ok' or the error text
    duration_ms    INTEGER,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS login_attempts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    email      TEXT    NOT NULL COLLATE NOCASE,
    ip_address TEXT,
    succeeded  INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_login_attempts_email ON login_attempts(email, created_at);
