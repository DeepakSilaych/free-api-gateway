FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY llm_gateway/ ./llm_gateway/

EXPOSE 8000
CMD ["uv", "run", "uvicorn", "llm_gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
