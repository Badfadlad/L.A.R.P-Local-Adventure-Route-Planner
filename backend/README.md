# L.A.R.P Backend — Local Adventure Route Planner

FastAPI + SQLAlchemy + Pydantic backend for L.A.R.P: discover places, build trips (routes) out of them, estimate the budget, bookmark places and review them after your trip.

**Team:** Anay Keswani · Nutsa Papavadze · Arjay Lagera · Mitchell Naguib

---

## Setup

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.14 as pinned in `.python-version`). For Docker, PostgreSQL and the test commands see the [root README](../README.md); this section is the short local version.

```bash
# 1. Clone the repo and go into the backend folder
git clone https://github.com/Badfadlad/L.A.R.P-Local-Adventure-Route-Planner.git
cd L.A.R.P-Local-Adventure-Route-Planner/backend

# 2. Install dependencies (creates .venv, includes the dev group)
uv sync

# 3. Create your local config, then edit .env and set SECRET_KEY (required).
cp .env.example .env               # Windows: copy .env.example .env
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste the output as SECRET_KEY=...

# 4. Start PostgreSQL (run this from the repo root):
#      docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db
#    then create the database tables (needs a valid SECRET_KEY in .env)
uv run alembic upgrade head

# 5. (Optional) add sample San Diego places
uv run python scripts/seed.py

# 6. Run the server
uv run uvicorn app.main:app --reload --app-dir src
```

All commands are run from inside the `backend/` folder.

Open **http://127.0.0.1:8000/docs** for the interactive API docs (Swagger UI).

`SECRET_KEY` is required: the app (and every `alembic` command, because it reads the same settings) refuses to start without one that is at least 32 characters and not a placeholder such as `change-me`.

The application database is PostgreSQL (Docker, the demo, and local development via `docker-compose.dev.yml`; set `DATABASE_URL`, see the root README). If `DATABASE_URL` is not set, the settings fall back to a local SQLite file (`larp.db`), which is only meant for quick throwaway runs. Its tables are created and updated by **Alembic migrations** (`alembic upgrade head`), not on startup; the app refuses to start if the database is not up to date. `larp.db` is gitignored.

### Existing database created before Alembic

If you already have a `larp.db` (or a Postgres database) from before migrations were added, its tables exist but Alembic does not know about them yet. Do this once:

1. **Back it up** (copy `larp.db`, or `pg_dump` for Postgres).
2. `alembic stamp 0001_baseline` tells Alembic "the tables already match the baseline" without changing anything.
3. `alembic upgrade head` applies the newer migrations (for example, adds the `users.is_admin` column) and keeps all your data.

With Docker: `docker compose run --rm backend alembic stamp 0001_baseline`, then `docker compose run --rm backend alembic upgrade head`. The backend container refuses to start on such a database until you do this; it never stamps automatically.

**Never run `alembic downgrade` against a real database that holds data you care about without a backup first.**

### Admin accounts

Only admins can create, edit or delete places (anyone can read them). There is no sign-up path to admin; promote an existing user from the command line:

```bash
uv run python scripts/make_admin.py <username>             # grant
uv run python scripts/make_admin.py <username> --revoke    # remove
```

The script prints which database it is using. Admin rights are checked against the database on every request, so a revoke takes effect immediately.

### Run the tests

```bash
uv run pytest            # add --cov for the coverage check (fails below 50%)
```

---

## Project structure

```
backend/
├── pyproject.toml, uv.lock             dependencies (requirements.txt is generated from uv.lock)
├── .env.example                        config template (copy to .env)
├── alembic.ini, migrations/            database migrations (Alembic)
├── scripts/                            seed.py, migrate.py, make_admin.py
├── tests/                              pytest tests
└── src/app/
    ├── main.py              creates the FastAPI app (checks the database is migrated)
    ├── api/v1/routes.py     plugs every router in under /api/v1
    ├── core/
    │   ├── settings.py      config from .env
    │   ├── database.py      engine, SessionLocal, Base, get_db()
    │   ├── dependencies.py  shared Depends() (get_db, later get_current_user)
    │   └── auth.py          password hashing + JWT (Part 5)
    ├── models/              SQLAlchemy tables (Part 2)
    ├── schemas/             Pydantic request/response models (Part 2)
    ├── repository/          database queries / CRUD (Part 3)
    ├── services/            business logic + errors (Part 3)
    └── routes/              API endpoints (Part 4)
```

**How a request flows:**
`routes/` (HTTP in/out) → `services/` (rules, 404/403/409 errors) → `repository/` (SQL queries) → `models/`.
`schemas/` validate what comes in and shape what goes out.

---

## Data model

```
User 1───* Trip 1───* TripStop *───1 Place
  │                                   │
  ├───* Bookmark *────────────────────┤
  └───* Review   *────────────────────┘
               └── (optional) Trip
```

| Model | What it is | Key fields |
|---|---|---|
| **User** | An account | `username`, `email` (both unique), `hashed_password`, `display_name`, `bio`, `home_city` |
| **Place** | Anything you can visit: restaurant, park, shop… | `name`, `category`, `subcategory`, `neighborhood`, `city`, `latitude/longitude`, `estimated_cost` (per person, 0 = free), `typical_duration_minutes` |
| **Trip** | A saved route, e.g. "Date Night" | `user_id`, `name`, `destination`, `trip_date`, `start_time`, `transport_mode`, `budget`, `status` (`planned`/`completed`), `completed_at` |
| **TripStop** | One stop in a trip | `trip_id`, `place_id`, `position` (1, 2, 3…), `arrival_time`, `duration_minutes`, `estimated_cost` (optional override) |
| **Bookmark** | A saved place | `user_id`, `place_id`, `note` — unique per user + place |
| **Review** | Post-trip rating | `user_id`, `place_id`, optional `trip_id`, `rating` (1–5, enforced), `comment`, `visited_on` |

**Enums** (`models/enums.py`):
- `PlaceCategory`: food, cafe, park, shop, activity, museum, viewpoint, beach, nightlife, other
- `TransportMode`: walking, driving, biking, transit
- `TripStatus`: planned, completed

**Computed values.** These aren't stored in the database. The models calculate them, and the schemas return them automatically:
- `Trip.estimated_total` is the sum of each stop's cost (the stop's override if set, otherwise the place's `estimated_cost`)
- `Trip.remaining_budget` = `budget - estimated_total`
- `Trip.overall_rating` is the average rating of the reviews linked to the trip
- `Trip.stop_count`, `Place.average_rating`, `Place.review_count`

**Deletes.** Deleting a user deletes their trips, stops, bookmarks and reviews. Deleting a trip deletes its stops, while reviews stay and just lose the trip link. Places are shared and are never deleted along with a user.

### Feature → where it lives

| Feature | Models / schemas |
|---|---|
| Profile creation | `User`, `UserCreate`, `UserProfile` (includes trip/bookmark/review counts) |
| Location discovery / search | `Place`, `PlaceSearchParams` (q, category, neighborhood, city, min/max cost) |
| Route creation | `Trip` + `TripStop`, `TripCreate` (stops can be nested), `TripStopReorder` |
| Budget prediction | `Trip.budget`, `estimated_total`, `remaining_budget` |
| Multiple stored routes | many `Trip`s per `User` |
| Post-trip review | `Review`, `ReviewCreate` |
| Bookmarks | `Bookmark`, `BookmarkCreate` |
| Travel history | trips where `status = completed` |
| Itinerary overview | `TripRead` (stops in order, cost, budget, rating) |

