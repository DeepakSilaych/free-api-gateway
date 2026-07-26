FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# libpq for psycopg2, gcc for any wheel with C extensions
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 gcc libpq-dev python3-dev \
 && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
# Regenerate the lockfile because dependencies changed (sqlmodel, asyncpg,
# psycopg2-binary, alembic, pydantic-settings).
RUN uv lock && uv sync --no-dev --no-install-project

COPY llm_gateway/ ./llm_gateway/

EXPOSE 8000
# WORKERS>1 requires REDIS_URL so rate-limit state is shared across processes.
CMD ["sh", "-c", "uv run uvicorn llm_gateway.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS:-1}"]
