# Fakelos (Φάκελος)

**Intelligent Application Management System for Admission to Postgraduate Study Programs**

[![Version](https://img.shields.io/badge/version-2.0.0-blue)](CHANGELOG.md) [![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](pyproject.toml) [![License](https://img.shields.io/badge/license-MIT-green)](LICENSE) [![Tests](https://github.com/StidhiWonder/Fakelos/actions/workflows/tests.yml/badge.svg)](https://github.com/StidhiWonder/Fakelos/actions/workflows/tests.yml)

Bachelor's thesis project · University of Piraeus · Department of Informatics · 2026

Fakelos is a Greek-language, responsive web application for managing postgraduate admissions. It supports the lifecycle of an application from registration and document submission to evaluation, interview scheduling and a human admissions decision. Its central research contribution is content-aware document verification rather than a simple file-presence check.

This repository is a portfolio publication of the submitted v2.0.0 software, with English documentation. The application code is preserved. It is an academic prototype, not an operational university admissions service.

[Greek installation and usage guide](README_EL.md) · [Evaluation results](results/evaluation_rules.md) · [Architecture](docs/ARCHITECTURE.md) · [Acceptance and limitations](docs/ACCEPTANCE.md)

## Highlights

- Four-step application wizard with saved drafts, resubmission and a stable protocol number.
- Configurable requirements per postgraduate program: document types, required fields, minimum grade, verification settings and interviews.
- PDF/DOCX text extraction, deterministic content checks and optional OpenAI-compatible or Anthropic language-model integration.
- Role-based applicant, evaluator and administrator workspaces; independent human scoring and administrative override.
- Explicit state transitions, status history, interview booking, statistics and filtered CSV exports.
- Privacy-oriented controls: consent records, personal-data export, correction and deletion requests, retention settings and audit trails.
- Responsive Greek interface with locally served Bootstrap, icons and fonts; no CDN required.

## Technology stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.10+, Flask application factory and six blueprints |
| Frontend | Jinja2, Bootstrap 5, HTML, CSS, JavaScript |
| Storage | SQLite, parameterized SQL, local document storage outside the web root |
| Verification | Rule engine, optional LLM HTTP adapter, identifier masking |
| Quality | pytest, Ruff, GitHub Actions, reproducible evaluation script |

## Architecture

```mermaid
flowchart TD
  A[Applicant browser] --> W[Flask / Jinja2]
  B[Evaluator browser] --> W
  C[Administrator browser] --> W
  W --> S[Business service layer]
  S --> D[(SQLite)]
  S --> F[Private file storage]
  S --> V[Document verification]
  V --> E[Text extraction]
  E --> R[Local rule engine]
  E --> P[Optional redaction and LLM adapter]
  R --> H[Code-level checks and verdict]
  P --> H
  H --> S
```

The HTTP layer is separated from business services. A centralized workflow module controls permitted status transitions and records history. Program-specific requirements are stored in the database, rather than hard-coded into the submission form.

## Quick start — Windows CMD

Install Python 3.10 or later (Python 3.13 was used in the original evaluation). Run from the repository root in a fresh local demo environment:

```cmd
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock
copy .env.example .env
set "AI_PROVIDER=none"
set "AI_API_KEY="
set "DEMO_MODE=1"
.venv\Scripts\python.exe -m flask --app wsgi seed-demo
.venv\Scripts\python.exe -m flask --app wsgi run --host 127.0.0.1 --port 5000
```

Open <http://127.0.0.1:5000>. On Linux/macOS, use `python3 -m venv .venv`, `.venv/bin/python`, `cp` instead of `copy`, and `export AI_PROVIDER=none AI_API_KEY= DEMO_MODE=1`.

The rule engine needs no AI API key or subscription. The demo credentials below are deliberately public and must never be used for a network-accessible deployment.

| Role | Demo email | Demo password |
|---|---|---|
| Applicant | `applicant@email.com` | `test1234` |
| Evaluator | `evaluator@uni.gr` | `eval1234` |
| Administrator | `admin@uni.gr` | `admin1234` |

### Five-minute demonstration

1. Sign in as an applicant and open the incomplete application ending in `00008`.
2. Inspect the document-level explanations: a vocational certificate is in the degree slot and a declaration belongs to another person.
3. Reopen the application and replace those files with `01_Ptychio_ΔΕΙΓΜΑ.pdf` and `09_Ypefthini_Dilosi_ΔΕΙΓΜΑ.pdf` from `sample_documents/`. Resubmit and check the resulting complete status.
4. Switch to the evaluator to review and score the dossier, then to the administrator to inspect history, program settings and interview slots.
5. Add a document requirement in the administrator's program settings and see it appear in the next application wizard.

All 12 included PDF fixtures are labeled synthetic demonstration documents. Use only these or other fictitious data for public demos. `seed-demo --reset` destroys the configured database and uploads; use it only in a disposable demo environment.

## Document verification and responsible AI

The verification pipeline extracts document text, selects either the rule-based engine or the configured LLM adapter, checks relevant holder and qualification-level constraints in code and stores an explained verdict. Unreadable documents and model errors are referred for review. The administrator can override automated document judgments; final admissions decisions are made by humans.

Optional LLM mode is configured through `.env.example` (`AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_API_URL`). It is not necessary for the demo. When enabled, the application masks specified identifiers from the document excerpt and records transmissions. Applicant names and declared academic details are still included in the prompt; masking is not anonymization. Do not send real applicant data to an external model for portfolio demonstrations.

The checks are heuristic and depend on extracted content. They do not authenticate documents or guarantee prompt-injection resistance. Live-model accuracy has not been measured in the submitted evaluation.

## Evaluation and quality

| Metric | Original reported result |
|---|---:|
| Automated tests | 114/114 passed |
| Synthetic document checks | 12/12 expected verdicts |
| Valid documents accepted | 9/9 |
| Invalid documents flagged | 3/3 |
| Application scenarios | 12/12 expected states |
| External model calls during rule evaluation | 0 |

The benchmark is small and author-created; it demonstrates expected behavior in controlled scenarios, not real-world accuracy. LLM adapters were tested with stubs. The original evidence is retained in `results/`; independent CI status is shown by the workflow badge only when GitHub has run it.

```cmd
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe scripts\evaluate.py --engine rules
```

The evaluation command regenerates the JSON and Markdown reports under `results/`, including machine-dependent timings. Run in a disposable copy if you want to retain the original evidence byte-for-byte. The existing CI matrix covers Ubuntu with Python 3.10, 3.12 and 3.13; its actual results must be checked after publication.

## Repository structure

```text
fakelos/                  Flask application and schema
  blueprints/             HTTP routes and role boundaries
  services/               Workflow, verification, privacy and other business logic
  templates/              Greek-language Jinja2 templates
  static/                 Local frontend assets and third-party notices
  schema.sql              Relational schema
sample_documents/         12 synthetic PDF fixtures
scripts/evaluate.py       Reproducible evaluation
results/                  Original rule-engine evidence
tests/                    Automated test suite
docs/                     Portfolio documentation
.github/workflows/        Original CI configuration
wsgi.py                   Application entry point
```

## Security boundaries and limitations

The implementation includes password hashing, login throttling, role and ownership checks, CSRF protection, security headers, file validation, authorized file access and audit records. These controls are not a certification of security or GDPR compliance.

- No OCR or verification of signatures, seals or official authenticity codes.
- No public REST API, email delivery or student-information-system integration.
- Synchronous document verification; SQLite is intended for a small academic department, not high-concurrency deployment.
- Real LLM evaluation, production deployment, privacy/legal assessment and independent security review remain outside the verified scope.
- The Flask development server and demo accounts are for local testing only.

## Academic context and citation

The thesis documents a comparison of five admissions platforms, eight use cases, 17 functional and 11 non-functional requirements, 20 primary screens, a 14-table data model and a reproducible evaluation. It was submitted as a Bachelor's thesis at the University of Piraeus, Department of Informatics.

See [CITATION.cff](CITATION.cff) for software citation details. The full thesis is not included in this repository; its distribution is governed by its separate copyright notice.

## License

The original software is licensed under [MIT](LICENSE). Bundled frontend assets and fonts retain their original [third-party notices](THIRD_PARTY_LICENSES.md). No model weights, private databases, API credentials or generated session keys are distributed.
