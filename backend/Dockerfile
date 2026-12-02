# L.A.R.P backend (FastAPI) - image used by docker-compose.yml in the repo root.
FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.12 /uv /uvx /bin/
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

# Dependencies first (cached layer): runtime group only, pinned by uv.lock.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
ENV PATH="/app/.venv/bin:$PATH"
RUN useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000
# Bring the database up to date, add the sample San Diego places (safe to repeat), then start the API.
CMD ["sh", "-c", "python scripts/migrate.py && python scripts/seed.py && uvicorn app.main:app --app-dir src --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
