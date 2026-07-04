# LLM Gateway

Self-hosted OpenAI-compatible gateway that pools free-tier API keys across providers. One endpoint, many providers, many keys per provider — with rotation, rate limiting, failover, and a management dashboard.

## Features

- **Key rotation** — N keys per provider, round-robin, each with its own rpm/rpd budget. 3 Groq keys = 3× throughput.
- **YAML config** — providers, keys, limits, and routing in `gateway.yaml` with `${ENV}` secret interpolation. Hot-reload from the dashboard.
- **Rate limiting** — sliding-window per upstream key (rpm + rpd) and per client key.
- **Failover** — upstream 429/5xx retries the next key; a key that 429s is benched for a cooldown; when a provider's keys are exhausted, requests fall through to its `fallback` provider.
- **Scales horizontally** — set `REDIS_URL` and run any number of workers/replicas; rate-limit state is shared atomically (Lua on Redis sorted sets).
- **Dashboard** — live per-key usage bars, cooldowns, request/error/token counters, client budgets, config reload, plus a chat playground.

## Architecture

```
                    ┌────────────────────────── gateway ──────────────────────────┐
 client ──auth──▶   │ main.py ─▶ registry.resolve(model) ─▶ proxy.dispatch        │
 (client_keys,      │              │                          │                   │
  per-client rpm)   │              ▼                          ▼                   │
                    │        model → provider        fallback chain: groq→gemini  │
                    │                                  │                          │
                    │                          keypool.acquire()  ── round-robin, │
                    │                                  │             skip cooling │
                    │                                  ▼                          │
                    │                          ratelimit backend                  │
                    │                          (memory | redis, rpm+rpd per key)  │
                    └──────────────────────────────────┬──────────────────────────┘
                                                       ▼
                                        upstream (Groq / Gemini / Ollama / …)
```

| Module | Responsibility |
|---|---|
| `config.py` | YAML load + `${ENV}` interpolation + validation (pydantic); legacy env-var fallback |
| `registry.py` | model → provider routing, fallback chains |
| `keypool.py` | round-robin key selection, per-key budgets, cooldowns |
| `ratelimit.py` | sliding-window limiter — in-memory or Redis (atomic Lua) |
| `proxy.py` | forwarding, retry across keys, provider failover, streaming |
| `metrics.py` | requests / errors / tokens / latency per provider+model |
| `main.py` | OpenAI-compatible API + admin API |
| `static/index.html` | dashboard + playground |

## Setup

```bash
cp .env.example .env            # secrets
cp gateway.yaml.example gateway.yaml   # limits, keys, models, routing

docker compose up -d --build    # gateway (4 workers) + redis on :4300
```

Dashboard at `http://localhost:4300` — paste your gateway key (stored in your browser only).

Bare-metal instead: `uv run uvicorn llm_gateway.main:app --port 4300` (in-memory limiter, single worker — no Redis needed).

## Configuration

Everything lives in `gateway.yaml`:

```yaml
gateway:
  client_keys:                 # who may call the gateway
    - key: ${GATEWAY_API_KEY}
      name: default
      rpm: 300
  default_provider: groq
  redis_url: ${REDIS_URL}      # empty = in-memory (single instance)

providers:
  groq:
    base_url: https://api.groq.com/openai/v1
    keys:                      # round-robin; empty entries are dropped
      - ${GROQ_API_KEY}
      - ${GROQ_API_KEY_2}
    limits: {rpm: 30, rpd: 14400}   # per key
    cooldown_seconds: 60            # bench a key after upstream 429/401
    fallback: gemini                # where to go when all keys are busy
    models: [llama-3.3-70b-versatile, ...]
```

Providers enable themselves when they have at least one non-empty key. Edit the file and hit **reload config** in the dashboard (or `POST /admin/reload`) — no restart.

## API

```bash
# chat completions (OpenAI-compatible, streaming supported)
curl -X POST http://localhost:4300/v1/chat/completions \
  -H "Authorization: Bearer $GATEWAY_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "groq/llama-3.3-70b-versatile", "messages": [{"role": "user", "content": "hello"}]}'

curl http://localhost:4300/v1/models -H "Authorization: Bearer $GATEWAY_API_KEY"
curl http://localhost:4300/admin/stats -H "Authorization: Bearer $GATEWAY_API_KEY"
curl -X POST http://localhost:4300/admin/reload -H "Authorization: Bearer $GATEWAY_API_KEY"
curl http://localhost:4300/health          # no auth
```

Model selection: `groq/llama-3.3-70b-versatile` (explicit) · `llama-3.3-70b-versatile` (auto-resolved) · unknown → `default_provider`.

## Scaling

- **One box:** leave `redis_url` empty — in-memory limiter, zero deps.
- **Multiple workers / replicas:** set `REDIS_URL` (docker-compose does this). The limiter runs atomic Lua on Redis sorted sets, so key budgets hold exactly across any number of processes. The gateway itself is stateless — put replicas behind any load balancer.
- Metrics counters are per-worker (dashboard-grade); export to Prometheus if you need exact cross-replica aggregation.

## Stack

Python 3.12 · FastAPI · httpx · PyYAML · Redis (optional) · uv · Docker
