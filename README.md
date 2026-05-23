# LLM Gateway

A self-hosted OpenAI-compatible API proxy that sits between your apps and LLM providers. One endpoint, multiple providers, shared rate limiting.

## Why

- Use a single API endpoint across all your projects
- Rate limiting handled centrally — no project can burn through your free tier
- Swap providers without changing client code
- Built-in web playground at the root URL

## Providers

| Provider | Status | Models |
|----------|--------|--------|
| **Groq** | Production | llama-3.3-70b-versatile, llama-3.1-8b-instant, qwen-3-32b, llama-4-scout, llama-4-maverick, gpt-oss-20b |
| **Gemini** | Ready | gemini-2.5-flash, gemini-2.5-pro |
| **Ollama** | Ready | Any local model |

Providers auto-enable when their API key is set in `.env`. No code changes needed.

## Adding a Provider

Add an entry to `PROVIDER_SPECS` in `llm_gateway/registry.py`:

```python
"openrouter": {
    "env_key": "OPENROUTER_API_KEY",
    "base_url": "https://openrouter.ai/api/v1",
    "rpm_env": "OPENROUTER_RPM",
    "rpm_default": 60,
    "models": ["meta-llama/llama-3.3-70b", "..."],
},
```

Then add `OPENROUTER_API_KEY=xxx` to `.env`. Done.

## Setup

```bash
cp .env.example .env
# fill in your API keys

docker compose up -d --build
```

Gateway runs on port `4300`. Playground at `http://localhost:4300`.

## API

Standard OpenAI-compatible endpoints:

```bash
# chat completions
curl -X POST http://localhost:4300/v1/chat/completions \
  -H "Authorization: Bearer $GATEWAY_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "groq/llama-3.3-70b-versatile", "messages": [{"role": "user", "content": "hello"}]}'

# list models
curl http://localhost:4300/v1/models \
  -H "Authorization: Bearer $GATEWAY_API_KEY"

# rate limit stats
curl http://localhost:4300/stats \
  -H "Authorization: Bearer $GATEWAY_API_KEY"

# health check (no auth)
curl http://localhost:4300/health
```

### Model Selection

```
groq/llama-3.3-70b-versatile   → explicit provider/model
llama-3.3-70b-versatile        → auto-resolved to groq
anything-unknown               → routed to DEFAULT_PROVIDER
```

## Architecture

```
llm_gateway/
├── config.py        # env vars (gateway key, default provider)
├── registry.py      # provider/model registry — add providers here
├── rate_limiter.py   # sliding window rate limiter (per-provider)
├── providers.py     # HTTP forwarding to upstream APIs
├── main.py          # FastAPI routes
└── static/
    └── index.html   # web playground
```

## Stack

- **Python 3.12** / **FastAPI** / **httpx**
- **uv** for dependency management
- **Docker** for deployment

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `GATEWAY_API_KEY` | Yes | Auth key for the gateway |
| `DEFAULT_PROVIDER` | No | Fallback provider (default: `groq`) |
| `GROQ_API_KEY` | No | Enables Groq provider |
| `GROQ_RPM` | No | Groq rate limit (default: 30) |
| `GEMINI_API_KEY` | No | Enables Gemini provider |
| `GEMINI_RPM` | No | Gemini rate limit (default: 15) |
| `OLLAMA_API_KEY` | No | Enables Ollama provider |
| `OLLAMA_BASE_URL` | No | Ollama endpoint (default: `http://localhost:11434/v1`) |
