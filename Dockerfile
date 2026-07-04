FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY llm_gateway/ ./llm_gateway/
COPY gateway.yaml.example ./

EXPOSE 8000
# WORKERS>1 requires REDIS_URL so rate-limit state is shared across processes.
CMD ["sh", "-c", "uv run uvicorn llm_gateway.main:app --host 0.0.0.0 --port 8000 --workers ${WORKERS:-1}"]
