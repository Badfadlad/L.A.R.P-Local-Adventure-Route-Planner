# Larp
Project Overview: Our LARP project stands for Local Adventure Route Planner which aims at providing users with an application where they will be able to find interesting local places, make a trip route, calculate expenses, save their routes, favorite locations, as well as provide their feedback via comments.

The FastAPI backend lives in [`backend/`](backend/) (data model, project structure: [`backend/README.md`](backend/README.md)). The Next.js + ShadCN UI frontend lives in [`frontend/`](frontend/) (pages, tests, security: [`frontend/README.md`](frontend/README.md)).

## Quick start (Docker only)

Prerequisites: Docker Desktop or Docker Engine with Compose v2, and ports 80 and 443 free.

```bash
docker compose up --build
```

Then open **https://localhost**. Caddy uses a local certificate, so your browser warns on the first visit: accept / proceed. API docs: https://localhost/docs.

This starts PostgreSQL 18, the FastAPI backend (Python 3.14, uv), the Next.js frontend (Node 26) and the Caddy HTTPS proxy.

On the first run:

- The backend entrypoint generates a `SECRET_KEY` and stores it in the `backend-secret` volume. It is reused on restarts and never printed.
- Migrations run automatically (empty database to head), then the seed adds the sample San Diego places (9; safe to repeat).

No `.env` is needed. Optionally copy `.env.example` to `.env` to set `POSTGRES_PASSWORD`, `SECRET_KEY` or the API keys below.

### API keys (optional)

The app works fully without any keys: Home shows our curated picks, maps fall back to the built-in map, routes and budgets use our own estimates, and the "Show real routes" button is hidden. To turn the live features on, put the keys in the **repo-root `.env`** (next to `docker-compose.yml`; never commit it), then `docker compose up -d` again:

| Variable | Used for |
|---|---|
| `GOOGLE_MAPS_SERVER_KEY` | Backend only, never sent to the browser: Google Places results on Home, place details and photos, and **Show real routes** (Google Routes). |
| `GOOGLE_MAPS_BROWSER_KEY` | The interactive Google map on Discover, place pages and the Route Builder. It is public by design; restrict it by HTTP referrer in Google Cloud. |
| `ANTHROPIC_API_KEY` | Understanding the Home prompt for logged-in users (falls back to our rules-based parser). |

`EXTERNAL_APIS_ENABLED=false` turns every external call off (and hides the browser key) even when keys are set.

The browser key's referrer restriction only allows **https://localhost** (Docker) and **http://localhost:3000** (local `npm run dev`); any other address shows the built-in map.

Known limitation: the Google map uses Google's `DEMO_MAP_ID` (required for advanced markers, see `frontend/src/components/maps/GoogleMap.jsx`). It is meant for development, so the map has Google's default style and no custom Map ID settings.

Stop with `docker compose down`. To reset completely, `docker compose down -v` **deletes the database**.

`docker-compose.yml` no longer uses the old `db-data` volume (it held PostgreSQL 16 data); the new one is `pg-data`. The old volume is left untouched; remove it manually only if you don't need it.

## Local development

Backend (needs [uv](https://docs.astral.sh/uv/)):

```bash
cd backend
uv sync                              # creates .venv, including the dev group
cp .env.example .env                 # Windows: copy .env.example .env
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"   # put the output in .env as SECRET_KEY=
```

`SECRET_KEY` is required outside Docker (no fallback). Then start PostgreSQL from the repo root (published on 127.0.0.1:5432 only):

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db
```

Set `DATABASE_URL=postgresql+psycopg://larp:larp-dev-password@localhost:5432/larp` in `backend/.env`, then from `backend/`:

```bash
uv run alembic upgrade head
uv run python scripts/seed.py
uv run uvicorn app.main:app --reload --app-dir src
```

`backend/requirements.txt` is a runtime-only export of `uv.lock` (`uv export --no-dev --no-hashes --no-emit-project -o requirements.txt`). Don't edit it by hand: change `pyproject.toml` and run `uv lock`. A plain venv with `pip install -r requirements.txt` (plus `pip install pytest httpx pytest-cov` for tests) also works; use that on Windows machines where Application Control blocks binaries installed from the uv cache.

Frontend: `cd frontend && npm ci && npm run dev`. The backend address (`NEXT_PUBLIC_API_URL`) is set in `frontend/.env.local`; see [`frontend/README.md`](frontend/README.md#setup).

## Database

PostgreSQL is the application / demo database. SQLite is used for throwaway test databases (backend unit tests in memory, Playwright e2e on `backend/e2e.db`), and as the settings' fallback (`larp.db`) only when `DATABASE_URL` is not set outside Docker.

Migrations: `uv run alembic upgrade head`, `uv run alembic current`. Inside Docker: `docker compose exec backend alembic current`.

Back up before any downgrade: `docker compose exec db pg_dump -U larp larp > backup.sql`. Never downgrade a database that holds real data without a backup.

## Testing

Backend (from `backend/`):

- `uv run pytest`
- `uv run pytest --cov`: fails below 50% coverage (currently about 98%).
- PostgreSQL migration test, with the dev database running:
  `LARP_TEST_POSTGRES_URL=postgresql+psycopg://larp:larp-dev-password@localhost:5432/larp uv run pytest tests/test_migrations.py`
  It creates and drops its own scratch database and never migrates the database named in the URL.

Frontend (from `frontend/`):

- `npm test`
- `npm run test:coverage`: thresholds are 50% for statements, branches, functions and lines (currently about 89 / 82 / 86 / 91).
- `npm run test:e2e`: Playwright on isolated ports 3100 / 8100 with its own `backend/e2e.db`; it never touches the dev database.

Integration tests: Playwright (`frontend/e2e/`) exercises the real Next.js frontend against the real FastAPI backend and an isolated test database (`backend/e2e.db`, ports 3100/8100). Run from `frontend/`: `npm run test:e2e` (first time: `npx playwright install`).

## Security

- `SECRET_KEY` must be at least 32 characters; placeholders such as `change-me` are rejected. There is no default outside Docker.
- In Docker, if `SECRET_KEY` is empty the entrypoint generates one and persists it in the `backend-secret` volume. A `SECRET_KEY` supplied in `.env` overrides it (and is validated like any other); changing it logs everyone out.
- Never commit `.env`, database files or backups (`.gitignore` covers them).
