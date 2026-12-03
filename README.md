# L.A.R.P (Local Adventure Route Planner)

L.A.R.P helps you plan a day out in San Diego. You describe the day you want, and the app suggests places, builds a route, and keeps track of what it will cost. You can save trips, bookmark places and leave reviews after a trip.

The backend is in [backend/](backend/) and the frontend is in [frontend/](frontend/). Each folder has its own README with more detail.

## Team

- Nutsa Papavadze
- Arjay Lagera
- Anay Keswani
- Mitchell Naguib

## Tech stack

- Frontend: Next.js, React, Tailwind CSS, ShadCN UI
- Backend: FastAPI, SQLAlchemy, Alembic, Python 3.14 with uv
- Database: PostgreSQL 18
- Docker Compose with a Caddy HTTPS proxy
- Optional APIs: Google Places, Maps and Routes, and Anthropic
- Tests: pytest, Jest with React Testing Library, and Playwright

## Quick start with Docker

You need Docker with Compose v2, and ports 80 and 443 free.

```bash
docker compose up --build
```

Open https://localhost. The certificate is local, so your browser will warn you the first time. Accept it and continue. The API docs are at https://localhost/docs.

On the first run, the database is created, migrations run, and 136 sample San Diego places are added. The backend also creates a `SECRET_KEY` and keeps it in the `backend-secret` volume, so you don't need a `.env` file.

To stop the app:

```bash
docker compose down
```

Running `docker compose down -v` also deletes the database.

Older versions used a volume called `db-data` (PostgreSQL 16). The app now uses `pg-data` and leaves `db-data` alone. You can delete `db-data` yourself if you don't need it.

## API keys (optional)

The app works without any keys. Home shows our own curated places, maps use a built-in map, and routes and costs use our own estimates.

To turn on the live features, put the keys in the `.env` file in the repo root (next to `docker-compose.yml`) and run `docker compose up -d` again. Never commit this file.

- `GOOGLE_MAPS_SERVER_KEY`: used only by the backend. It powers Google results on Home, place details and photos, and the "Show real routes" button.
- `GOOGLE_MAPS_BROWSER_KEY`: shows the Google map on Discover, place pages and the Route Builder. Restrict it by HTTP referrer in Google Cloud.
- `ANTHROPIC_API_KEY`: helps understand what logged-in users type on Home. Without it, the app uses its own rules.

Set `EXTERNAL_APIS_ENABLED=false` to turn off all outside calls, even if keys are set.

## Local development

Backend (you need [uv](https://docs.astral.sh/uv/)):

```bash
cd backend
uv sync
cp .env.example .env    # Windows: copy .env.example .env
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Paste the printed value into `backend/.env` as `SECRET_KEY`. Outside Docker the app will not start without it.

Start PostgreSQL from the repo root. It is only reachable from your own computer, on port 5432.

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db
```

The `DATABASE_URL` in `backend/.env.example` already points at this database. Then, from `backend/`:

```bash
uv run alembic upgrade head
uv run python scripts/seed.py
uv run uvicorn app.main:app --reload --app-dir src
```

If `DATABASE_URL` is not set, the backend falls back to a local SQLite file (`larp.db`). That is only for quick tests.

Frontend:

```bash
cd frontend
npm ci
npm run dev
```

The frontend reads the backend address from `frontend/.env.local`. See the [frontend README](frontend/README.md#setup).

Some notes:

- `backend/requirements.txt` is made from `uv.lock`. Don't edit it by hand. Change `pyproject.toml` and run `uv lock` instead.
- If uv doesn't work on your Windows machine, a normal venv with `pip install -r requirements.txt` also works. For tests, also install pytest, httpx and pytest-cov.
- Back up the database before a downgrade: `docker compose exec db pg_dump -U larp larp > backup.sql`

## Tests and coverage

Backend, from `backend/`:

```bash
uv run pytest
uv run pytest --cov
```

The coverage run fails below 50%. It is currently about 98%.

To test the migrations on PostgreSQL (with the dev database running):

```bash
LARP_TEST_POSTGRES_URL=postgresql+psycopg://larp:larp-dev-password@localhost:5432/larp uv run pytest tests/test_migrations.py
```

This test makes and deletes its own scratch database, so your data is safe.

Frontend, from `frontend/`:

```bash
npm test
npm run test:coverage
npx playwright install    # first time only
npm run test:e2e
```

Jest needs at least 50% coverage for statements, branches, functions and lines. It is currently about 90, 83, 87 and 91.

The Playwright tests are our integration tests. They run the real frontend against the real backend in five browsers. They use their own ports (3100 and 8100) and their own test database (`backend/e2e.db`), so they never touch your dev data.

## Security

- Login uses JWT tokens.
- `SECRET_KEY` must be strong. Short keys and placeholders like change-me are rejected. If none is set, Docker generates one.
- Only admins can add, edit or delete places.
- Changing your email or password needs your current password.
- API keys stay on the backend. Only the restricted browser map key reaches the browser, and `.env` is never committed.
- We store Google data only as allowed: place IDs, our own category and temporary coordinates, not names or addresses.

## Known limitations

- The Google map uses Google's `DEMO_MAP_ID` (needed for the map markers). It is meant for development, so the map has the default Google style.
- Our browser key only works on https://localhost and http://localhost:3000. On any other address you get the built-in map.
- Plan my day builds a trip from Google results found in the last 30 minutes. After that, search again.
- The daily limit on outside API calls is kept in memory, so it resets when the backend restarts.
- When all five browsers run at once, a Safari Playwright test sometimes fails. It passes when run on its own.
