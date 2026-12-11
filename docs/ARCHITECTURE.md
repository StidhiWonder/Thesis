# Architecture — Fakelos v2.0.0

The submitted application uses a Flask application factory, six blueprints (`auth`, `account`, `files`, `applicant`, `evaluator`, `admin`) and a service layer. `workflow.py` centralizes status transitions and history. `programs.py` and `completeness.py` make admission requirements configurable. `verification.py`, `rules.py`, `identity.py`, `llm.py`, `redaction.py` and `text_extraction.py` implement document checking.

## Relational model

14 tables in `fakelos/schema.sql`: users, programs, program_documents, applications, documents, evaluations, status_history, interview_slots, interviews, notifications, privacy_requests, audit_log, ai_calls, login_attempts. SQLite foreign keys and uniqueness constraints support data integrity. Uploaded files are stored separately from the database, outside the static directory.

## Workflow and trust boundaries

```mermaid
flowchart LR
  A[Draft] --> B[Submit]
  B --> C[Completeness and content checks]
  C --> D[Incomplete]
  D --> A
  C --> E[Complete]
  E --> F[Human evaluation]
  F --> G[Interview if required]
  F --> H[Human final decision]
  G --> H
```

This is a simplified workflow, not an exhaustive state-transition diagram. See `fakelos/constants.py` and `fakelos/services/workflow.py` for the authoritative rules.

Without a configured model the verification runs locally. In optional LLM mode, the application sends a bounded text excerpt and declared academic details to the configured provider, applies identifier masking if enabled, records calls and compares extracted identity and issuer information in code. These checks do not prove authenticity; missing or misleading extracted fields may affect results. Staff can review or override the document verdict. The application is an academic prototype, not a production assurance claim.
