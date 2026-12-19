# AI Code Review Assistant

![Tests](https://github.com/Aliyan2568/ai-code-review-assistant/actions/workflows/tests.yml/badge.svg)

A FastAPI service that reviews Python code for bugs, security issues, and inefficiencies.
It combines a rule-based static analyzer (built on Python's `ast` module code is parsed, never executed)
with an AI review powered by Groq, and stores review history in PostgreSQL.

## Features

- **Static analysis**: bare `except`, mutable default arguments, `eval`/`exec`, `shell=True`,
  `== None` comparisons, hardcoded secrets, unsafe `pickle`/`yaml` deserialization,
  weak hashes (MD5/SHA-1), `requests` calls without a timeout, `os.system`/`os.popen`,
  `except Exception: pass`, syntax errors
- **AI review** via Groq (optional: static results are still returned if the AI is disabled or fails)
- **Web UI** at `/ui` for running reviews and browsing history
- **Review history** saved to PostgreSQL, with listing, detail, delete, and aggregate stats

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate          
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your values:

```env
DATABASE_URL=postgresql+psycopg://postgres:<password>@localhost:5432/code_review
GROQ_API_KEY=<your-groq-api-key>   # leave empty to disable AI review
# Optional
GROQ_MODEL=llama-3.3-70b-versatile
LOG_LEVEL=INFO
GITHUB_TOKEN=<token>   # for /review/pr on private repos or a higher rate limit
API_KEY=<secret>       # require an X-API-Key header on all review endpoints
```

Create the database (skipped if it already exists):

```bash
python scripts/create_db.py
```

The app runs database migrations (Alembic) automatically on startup.

### Database migrations

Schema changes are managed with [Alembic](https://alembic.sqlalchemy.org/). After changing `app/models.py`:

```bash
alembic revision --autogenerate -m "describe the change"   # creates a file in alembic/versions/ — review it
alembic upgrade head                                       # apply (also happens on app startup)
alembic downgrade -1                                       # undo the last migration
alembic current                                            # show the current revision
```

## Run

```bash
uvicorn app.main:app --reload
```

Web UI: http://localhost:8000/ui — paste code or pick a `.py` file, run a review, and browse history.

Interactive API docs: http://localhost:8000/docs

### Run with Docker

```bash
docker build -t ai-code-review-assistant .
docker run --env-file .env -p 8000:8000 ai-code-review-assistant
```

If Postgres runs on your machine (not in Docker), use `host.docker.internal` instead of `localhost` in `DATABASE_URL`.

### Run with Docker Compose (app + Postgres)

```bash
docker compose up --build
```

This starts PostgreSQL and the API together. Compose sets `DATABASE_URL` to the bundled database
(override the password with `POSTGRES_PASSWORD`); `GROQ_API_KEY` and other settings are read from `.env`.
Data is kept in the `pgdata` volume — `docker compose down -v` deletes it.

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | API and database status |
| GET | `/rules` | List every static analysis rule |
| POST | `/analyze` | Static analysis only (no AI, nothing saved) |
| POST | `/review` | Static + AI review, saved to history |
| POST | `/review/file` | Same as `/review`, but upload a `.py` file (multipart form field `file`) |
| POST | `/review/diff` | Review a unified diff: only issues on added lines. Send `{"diff": ..., "files": {path: new content}}`; new files are rebuilt from the diff |
| POST | `/review/pr` | Review a GitHub pull request by URL (`{"url": "https://github.com/owner/repo/pull/1"}`); set `GITHUB_TOKEN` for private repos |
| GET | `/reviews` | List saved reviews (`limit`, `offset`, `filename`, `min_severity`) |
| GET | `/reviews/stats` | Totals by severity and most common rules |
| GET | `/reviews/{id}` | Full review with code and issues |
| GET | `/reviews/{id}/export` | Download a review as a Markdown report |
| DELETE | `/reviews/{id}` | Delete a review |

Example:

```bash
curl -X POST http://localhost:8000/review \
  -H "Content-Type: application/json" \
  -d '{"code": "x = eval(input())\n", "filename": "demo.py"}'

# or upload a file
curl -X POST http://localhost:8000/review/file -F "file=@my_script.py"
```

If `API_KEY` is set, add `-H "X-API-Key: <secret>"` to every request except `/`, `/health` and `/ui`.

The AI-backed endpoints (`/review`, `/review/file`, `/review/diff`, `/review/pr`) are limited to `RATE_LIMIT_PER_MINUTE` requests per client IP (default 10, `0` turns it off) and return `429` with a `Retry-After` header when exceeded.

### Silencing a rule

Add a `# noqa` comment to a line to hide every issue on it, or name the rules to hide only those:

```python
data = pickle.loads(blob)  # noqa: unsafe-deserialization
```

Rule ids are listed by `GET /rules`. Codes from other tools (e.g. `# noqa: F401`) do not silence this analyzer's rules.

## Tests

```bash
pytest
```

Tests use an in-memory SQLite database and mock the Groq API, so no Postgres or API key is needed.
They also run on every push and pull request via GitHub Actions (`.github/workflows/tests.yml`).
