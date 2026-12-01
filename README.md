# Jobsearch Norway

A local, single-user tool for a Norwegian job search. It pulls vacancies from
several sources into a SQLite database, scores each one against a personal
profile, hides categorically unreachable ones (missing licences, regulated
professions, ...), and tracks the application pipeline in a small web UI
(list, filters, kanban, notes, flag queue). Python, FastAPI, Jinja2/HTMX,
SQLite. It runs on `127.0.0.1` only; there are no accounts and no hosting.

Sources: NAV public feed, Jobbnorge, EasyCruit (public `list.xml` export), and
finn.no and LinkedIn job-alert digests read from your own Gmail mailbox over
IMAP. See `PRODUCT.md` for scope and `DESIGN.md` for the UI.

## Setup

```
python -m venv .venv
# activate it (Windows: .venv\Scripts\activate, Unix: source .venv/bin/activate)
pip install -r requirements.txt        # runtime
pip install -r requirements-dev.txt    # runtime + tests
```

Personal data is never committed. Copy `profile/personal.json.example` to
`profile/personal.json` (gitignored) and fill it in; the CV/letter builders
read it. The database is created on first use at `data/jobsearch.db`
(gitignored, backed up to `data/backups/` before every sync).

### Configuration

- `NAV_FEED_TOKEN` (environment variable): bearer token for the NAV
  stillingsfeed. If unset, the client falls back to NAV's public
  experimentation token, which rotates irregularly.
- `credentials/` (gitignored, create it yourself):
  `credentials/gmail_app_password.json` with `{"email": "...", "app_password": "..."}`.
  The app password comes from your Google account (requires 2-Step
  Verification). It is only used to read the digest mails read-only over IMAP.
  Without it the Gmail-based sources report an auth error and the rest still sync.

## Run

Web app:

```
python -m uvicorn web.app:app --reload --host 127.0.0.1 --port 8000
```

Then open http://127.0.0.1:8000. The "Sync now" button runs the full pipeline.

Sync from the command line (same pipeline as the button, prints a JSON summary):

```
python sync.py
```

## Tests

```
python -m pytest -q
```

Tests use temporary databases and never touch `data/jobsearch.db`.
`scripts/smoke_gmail.py` is a live IMAP smoke script, not a test.
