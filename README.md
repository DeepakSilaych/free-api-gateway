# LLM Gateway

One OpenAI-compatible endpoint in front of all your free-tier LLM keys. Add N keys per provider, get N times the rate limit, and let the gateway rotate, bench, and fail over so your client never sees a 429.

## Why

Free tiers are generous per key and stingy per account. Each key gets its own small requests-per-minute and requests-per-day quota, and you usually own a few keys across a few providers. Using them from application code means hand-rolled rotation, 429 handling, and no shared view of what is left.

This gateway keeps every key in Postgres with its own rpm and rpd budget, picks the next live key with weighted round-robin, tracks the budgets in a sliding window (in memory or in Redis when you run more than one worker), and walks a fallback chain to another provider when a pool is empty. Clients speak OpenAI, Anthropic, or Gemini to it; upstream can be any of the five supported providers. Every request lands in a `usage_events` row with tokens, cost, and latency.

## Demo

<!-- TODO: screenshot of the dashboard live tab showing per-key rpm bars and cooldowns -->

## Quickstart

Requires Docker with Compose. The compose file starts Postgres 16, Redis 7, and the gateway on port 8000.

```bash
git clone https://github.com/DeepakSilaych/free-api-gateway.git
cd free-api-gateway
docker compose up -d --build
curl localhost:8000/health
```

Register a provider and a key through the admin API (the compose file sets the admin token to `dev-token-change-me`). Any OpenAI-compatible host works; Groq is used here.

```bash
ADMIN="Authorization: Bearer dev-token-change-me"
JSON="Content-Type: application/json"

PID=$(curl -s -X POST localhost:8000/admin/providers -H "$ADMIN" -H "$JSON" \
  -d '{"name":"groq","adapter_type":"groq","base_url":"https://api.groq.com/openai/v1"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')

curl -s -X POST localhost:8000/admin/providers/$PID/keys -H "$ADMIN" -H "$JSON" \
  -d '{"secret":"gsk_your_first_key","rpm":30,"rpd":14400}'
curl -s -X POST localhost:8000/admin/providers/$PID/keys -H "$ADMIN" -H "$JSON" \
  -d '{"secret":"gsk_your_second_key","rpm":30,"rpd":14400}'
```

Create a client key. The raw secret is returned once in this response; copy it.

```bash
curl -s -X POST localhost:8000/admin/clients -H "$ADMIN" -H "$JSON" -d '{"name":"laptop","rpm":300}'
```

Call the gateway. The `provider/model` form needs no route rows.

```bash
curl -s localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer gw_paste_client_secret_here" -H "$JSON" \
  -d '{"model":"groq/llama-3.3-70b-versatile","messages":[{"role":"user","content":"hello"}]}'
```

Streaming: add `"stream": true` to the body and `-N` to curl. Open `http://localhost:8000` and paste the admin token for the dashboard (providers, routes, clients, usage, live pool state, playground). `http://localhost:8000/docs` has the OpenAPI schema.

Skipping the client key is allowed: while the `client_keys` table is empty the gateway accepts any bearer token (`llm_gateway/middleware/auth.py`).

### Without Docker

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), and a reachable Postgres. Redis is optional for a single process.

```bash
docker compose up -d postgres        # or point GATEWAY_DATABASE_URL at your own
uv sync
GATEWAY_DATABASE_URL=postgresql+asyncpg://gw:gw@localhost:5432/llmgateway \
GATEWAY_ADMIN_TOKEN=dev-token-change-me \
uv run uvicorn llm_gateway.main:app --port 8000
```

Settings are also read from a `.env` file in the working directory, using the same `GATEWAY_` prefix.

## How it works

```
 client                                        llm_gateway/
 ──────                                        ─────────────
 POST /v1/chat/completions  (OpenAI)     ──▶  api/openai.py     ┐
 POST /v1/messages          (Anthropic)  ──▶  api/anthropic.py  ├─ adapter.parse_native_input
 POST /v1beta/models/{m}:generateContent ──▶  api/gemini.py     ┘  → NormalizedRequest (OpenAI shape)
                                                     │
                                                     ▼
                                   middleware/pipeline.py  (before hooks, in order)
                                   ├─ auth.py        bearer → client_keys row
                                   ├─ rate_limit.py  client:{id}:rpm window, monthly USD budget
                                   └─ routing.py     routing/chain.py: Exact → Prefix → Regex → Fallback
                                                     │  candidates sorted by priority
                                                     ▼
                                   dispatch.py  for each candidate provider:
                                     key_pool.py acquire()  weighted round-robin over live keys
                                       skip if cooling  →  try_acquire(rpd)  →  try_acquire(rpm)
                                     adapters/<type>.py translate_request  →  httpx  →  upstream
                                       429 / 5xx        try next key (401/403/429 also bench the key)
                                       other 4xx        return upstream error to client
                                       pool empty       next candidate (fallback provider)
                                                     │
                                                     ▼
                                   middleware/usage.py  after hook → usage_events row
                                   (tokens, cost from models pricing, latency, status, error)

 ratelimit.py   InMemoryRateLimiter (single process)  |  RedisRateLimiter (sorted set + Lua)
 models/        tenants, providers, provider_keys, models, routes, client_keys, usage_events
```

1. `api/openai.py`, `api/anthropic.py`, `api/gemini.py` accept the three inbound dialects. Each hands the body to the matching adapter's `parse_native_input`, which produces one internal `NormalizedRequest` shaped like an OpenAI chat completion (`adapters/base.py`).
2. `middleware/auth.py` looks the bearer token up in `client_keys`. `middleware/rate_limit.py` charges `client:{id}:rpm` and, if the key has `monthly_budget_usd`, sums this month's `usage_events.cost_usd` and returns 402 when it is spent.
3. `routing/chain.py` runs four routers. `ExactRouter`, `PrefixRouter`, and `RegexRouter` read `routes` rows (`match_type` exact, prefix, regex). `PrefixRouter` also understands `provider/model` with no row at all (priority 200). `FallbackRouter` then follows `providers.fallback_provider_id` from every candidate, dropping priority by 100 per hop. The chain sorts by priority and dedupes on (provider, upstream model). No candidates means 400.
4. `dispatch.py` walks candidates in order. For each it asks `key_pool.py` for a lease. `KeyPool.acquire` expands keys by `weight`, starts after the last used slot, skips keys in cooldown, then calls `try_acquire` on the key's `rpd` bucket and then its `rpm` bucket. A key that fails either check is skipped without blocking.
5. The provider adapter builds the outbound request. On 429 or 5xx the next key is tried. A 401, 403, or 429 also benches the key for `cooldown_seconds`. Any other 4xx (401 and 403 included) is returned to the client as-is. When a pool has no usable key the next candidate is tried. When nothing is left the client gets 503.
6. `ratelimit.py` implements the sliding window. In-memory is a timestamp list per bucket behind an asyncio lock. Redis is a sorted set per bucket updated by a Lua script (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `EXPIRE` in one atomic call), so N uvicorn workers or replicas cannot overshoot a key's budget.
7. `middleware/usage.py` runs after the response (or after the stream drains) and inserts one `usage_events` row. Cost comes from `models.cost_input_per_1k` and `cost_output_per_1k` for the upstream model, defaulting to 0.

## Features

| Area | What the code does | Where |
|---|---|---|
| Key pooling | Any number of keys per provider, each with its own `rpm`, optional `rpd`, and `weight` for weighted round-robin | `key_pool.py`, `models/provider_key.py` |
| Rate limiting | Sliding-window counters per upstream key (rpm, rpd) and per client key (rpm); in memory or shared through Redis | `ratelimit.py` |
| Cooldowns | Key benched for `cooldown_seconds` after upstream 401, 403, or 429 | `key_pool.py` |
| Failover | Retry next key on 429 and 5xx, then next provider along the `fallback_provider_id` chain | `dispatch.py`, `routing/fallback.py` |
| Routing | `exact`, `prefix`, `regex` routes with `priority` and optional `target_model` rewrite; `provider/model` shorthand | `routing/` |
| Inbound dialects | OpenAI chat completions, Anthropic messages, Gemini generateContent | `api/` |
| Upstream adapters | `openai`, `groq`, `ollama`, `anthropic`, `gemini` (native REST or Google's OpenAI-compat URL) | `adapters/` |
| Streaming | SSE on all three inbound endpoints; upstream chunks re-serialised as OpenAI `chat.completion.chunk` lines | `dispatch.py` |
| Tools and images | OpenAI tools passed through; translated to Anthropic `tools`; data-URL images translated for Anthropic and Gemini | `adapters/anthropic.py`, `adapters/gemini.py` |
| Budgets | Per-client `monthly_budget_usd`, enforced from recorded cost (402 when exhausted) | `middleware/rate_limit.py` |
| Usage ledger | One `usage_events` row per request; daily, per-model, per-client rollups | `middleware/usage.py`, `api/admin/usage.py` |
| Admin API | CRUD for providers, keys, models, routes, clients; live pool stats | `api/admin/` |
| Dashboard | Single-file Alpine.js UI: providers, routes, clients, usage tables, live per-key bars and cooldowns, chat playground | `static/index.html` |
| YAML seed | Optional one-time import of providers, keys, models, and client keys on first boot | `bootstrap.py` |

### OpenAI compatibility

Only chat completions and model listing are implemented.

| Endpoint | Body dialect | Streaming | Auth |
|---|---|---|---|
| `POST /v1/chat/completions` | OpenAI | yes | client key |
| `GET /v1/models` | | | none; lists enabled `models` rows, `owned_by` is the provider name |
| `POST /v1/messages` | Anthropic | yes (OpenAI SSE) | client key |
| `POST /v1beta/models/{model}:generateContent` and `:streamGenerateContent` | Gemini | yes (OpenAI SSE) | client key |
| `GET /health` | | | none |

Model resolution: `groq/llama-3.3-70b-versatile` picks the provider named `groq` directly. A bare name like `llama-3.3-70b-versatile` needs a matching `routes` row (the YAML seed creates an exact route per model). Unknown names return 400.

### Upstream providers

| `adapter_type` | Wire format | Notes |
|---|---|---|
| `openai` | `POST {base_url}/chat/completions`, `Authorization: Bearer` | Works for any OpenAI-compatible host; unknown request fields pass through |
| `groq` | Same as `openai` | Alias |
| `ollama` | Same as `openai` | Drops the `Authorization` header when the key is empty or `ollama` |
| `anthropic` | `POST {base_url}/v1/messages`, `x-api-key`, `anthropic-version: 2023-06-01` | `max_tokens` defaults to 4096; stop reasons mapped both ways |
| `gemini` | `POST {base_url}/models/{m}:generateContent?key=` (native), or OpenAI format when `base_url` contains `/openai` | Thinking is disabled (`thinkingBudget: 0`) on 2.5+ and 3.x models unless the request body carries `thinking_budget` |

### Admin API

All routes under `/admin` need `Authorization: Bearer $GATEWAY_ADMIN_TOKEN`. The server answers 403 while the token is still the default `change-me`.

```
/admin/providers                     GET POST        /admin/providers/{id}   GET PATCH DELETE
/admin/providers/{id}/keys           GET POST        .../keys/{key_id}       PATCH DELETE
/admin/providers/{id}/models         GET POST        .../models/{model_id}   PATCH DELETE
/admin/routes                        GET POST        /admin/routes/{id}      PATCH DELETE
/admin/clients                       GET POST        /admin/clients/{id}     PATCH DELETE
/admin/usage/recent  /daily  /by_client  /by_model   GET
/admin/live/pools                    GET   per-key rpm/rpd used, cooldown remaining, weight
```

Key and client secrets are masked in list responses and returned raw only in the create response.

## Configuration

Runtime settings come from the environment (prefix `GATEWAY_`) or a `.env` file. See `llm_gateway/settings.py`.

| Variable | Default | Purpose |
|---|---|---|
| `GATEWAY_DATABASE_URL` | `postgresql+asyncpg://shared:shared@localhost:5432/llmgateway` | Postgres, async driver. Required |
| `GATEWAY_REDIS_URL` | empty | Empty means the in-memory limiter. Set it when running more than one worker or replica |
| `GATEWAY_ADMIN_TOKEN` | `change-me` | Admin API and dashboard token. Admin calls fail with 403 until changed |
| `GATEWAY_REQUEST_TIMEOUT` | `120.0` | httpx timeout in seconds for upstream calls |
| `GATEWAY_SEED_YAML_PATH` | empty | If set and the `providers` table is empty, import this file on boot |
| `GATEWAY_DATABASE_URL_SYNC` | derived | Sync DSN intended for Alembic; not used yet |
| `WORKERS` | `1` | Docker `CMD` only: uvicorn worker count |

Everything else is data in Postgres, edited through the admin API or dashboard and picked up on the next request.

| Row | Fields that change behaviour |
|---|---|
| provider | `adapter_type`, `base_url`, `cooldown_seconds` (60), `fallback_provider_id`, `enabled` |
| provider key | `secret`, `rpm` (30), `rpd` (null = no daily cap), `weight` (1), `enabled` |
| model | `name`, `cost_input_per_1k`, `cost_output_per_1k` (0), `context_window`; drives `/v1/models` and cost |
| route | `match_type` (exact, prefix, regex), `pattern`, `target_provider_id`, `target_model`, `priority` (100) |
| client key | `secret` (generated `gw_...` if omitted), `rpm` (300), `monthly_budget_usd` (null) |

Seed file format read by `bootstrap.py` (values are literal; there is no `${ENV}` substitution):

```yaml
gateway:
  client_keys:
    - {key: my-client-secret, name: default, rpm: 300}
providers:
  groq:
    base_url: https://api.groq.com/openai/v1
    keys: [gsk_one, gsk_two]
    limits: {rpm: 30, rpd: 14400}
    cooldown_seconds: 60
    fallback: gemini
    models: [llama-3.3-70b-versatile]
  gemini:
    base_url: https://generativelanguage.googleapis.com/v1beta
    keys: [AIza_one]
    limits: {rpm: 30}
    models: [gemini-2.5-flash]
```

The adapter type is inferred from the provider name or base URL (`anthropic`, `gemini`, `groq`, `ollama`, else `openai`). Each listed model gets a `models` row and an exact route at priority 100.

## Design decisions

- **Config is rows, not a file.** `KeyPoolManager.get` re-reads a provider's keys with one indexed query on every request, so a key added in the dashboard is used on the next call. There is no reload endpoint and nothing to restart.
- **Sliding window over sorted sets, not a token bucket.** Free tiers count "N in the trailing minute or day", and the window matches that exactly. `try_acquire` never blocks; a pool with nothing free fails fast to the next candidate and finally to 503 instead of queueing.
- **Counters are shared, cooldowns are not.** Budgets live in the `RateLimiter` (Redis when set), so replicas cannot overspend a key. Cooldowns are a per-process dict in `KeyPool`; the worst case is each worker benching a bad key once.
- **One internal request shape.** Everything between the API layer and the adapter sees an OpenAI-shaped `NormalizedRequest`, so routing, limits, and key selection are provider-agnostic. The cost is that the response dialect currently follows the upstream adapter (see Limitations).
- **Refuse the default admin token.** `require_admin` returns 403 while `GATEWAY_ADMIN_TOKEN` is `change-me`, so a forgotten default cannot ship as an open admin API.
- **Postgres only.** Tables use JSONB columns and the asyncpg driver; there is no SQLite path. Schema is created with `SQLModel.metadata.create_all` on every boot. Alembic is a declared dependency but no migrations exist yet.

## Project layout

```
llm_gateway/
  main.py          FastAPI app, lifespan wiring, / and /health
  settings.py      GATEWAY_* env settings (pydantic-settings)
  bootstrap.py     create tables, default tenant, optional YAML seed
  db.py            async engine and session factory
  dispatch.py      candidate loop, key retry, failover, stream wrapping
  key_pool.py      per-provider key pool: weighted round-robin, budgets, cooldowns
  ratelimit.py     sliding-window limiter, in-memory and Redis backends
  adapters/        provider dialects: base, openai, groq, ollama, anthropic, gemini
  routing/         request context, Exact / Prefix / Regex / Fallback routers, chain
  middleware/      auth, client rate limit and budget, routing, usage recorder
  api/             /v1/chat/completions, /v1/models, /v1/messages, Gemini endpoint
  api/admin/       CRUD, usage rollups, live pool stats
  models/          SQLModel tables
  static/          index.html dashboard (Alpine.js from CDN)
main.py            placeholder script, not the entrypoint
Dockerfile         uv image, installs libpq, runs uvicorn with $WORKERS
docker-compose.yml postgres + redis + gateway for local development
.env.example       stale; see Configuration for the real variable names
```

## Development

```bash
uv sync
uv run uvicorn llm_gateway.main:app --port 8000 --reload
```

There is no test suite, linter configuration, or CI workflow in the repository yet. `uv.lock` is not committed; the Dockerfile runs `uv lock` at build time.

## Limitations

- Streaming always emits OpenAI `chat.completion.chunk` SSE, even for `/v1/messages` and the Gemini endpoint (`dispatch.py`, marked TODO in code).
- Streaming forwards text deltas only; tool-call deltas and usage chunks from upstream are not passed to the client.
- Non-streaming responses are serialised by the upstream adapter, not by the endpoint you called. OpenAI-compatible upstreams return OpenAI shape; `anthropic` and native `gemini` upstreams return their own shape regardless of the inbound endpoint.
- Gemini native mode does not send tools. Image inputs are translated only when given as `data:` URLs; http image URLs are dropped for Anthropic and Gemini.
- `tpm` on keys, `conditions` on routes, and `supports_*` flags on models are stored but not enforced. The `audit_log` table exists but nothing writes to it.
- The `tenants` table exists, but all admin and routing paths use the single `default` tenant.
- Provider and client secrets are stored in plaintext in Postgres.
- `/admin/usage/by_client` accepts `days` but does not filter by it.

## Contributing

Open an issue or a pull request on [GitHub](https://github.com/DeepakSilaych/free-api-gateway). Keep changes small and point at the file they touch.

## License

No license file yet.
