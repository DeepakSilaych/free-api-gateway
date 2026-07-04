from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import ClientKey, load_config
from .keypool import mask
from .metrics import Metrics
from .proxy import dispatch
from .ratelimit import MINUTE, create_limiter
from .registry import Registry

STATIC_DIR = Path(__file__).parent / "static"
security = HTTPBearer()


class State:
    def __init__(self):
        self.reload()
        self.metrics = Metrics()
        self.client: httpx.AsyncClient | None = None

    def reload(self):
        self.config = load_config()
        self.limiter = create_limiter(self.config.gateway.redis_url)
        self.registry = Registry(self.config, self.limiter)


state = State()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    state.client = httpx.AsyncClient(timeout=state.config.gateway.request_timeout)
    yield
    await state.client.aclose()
    await state.limiter.close()


app = FastAPI(title="LLM Gateway", version="0.2.0", lifespan=lifespan)


async def _auth(creds: HTTPAuthorizationCredentials = Depends(security)) -> ClientKey:
    keys = state.config.gateway.client_keys
    if not keys:  # no keys configured — open gateway (local/dev)
        return ClientKey(key=creds.credentials, name="anonymous", rpm=10_000)
    ck = state.config.client_key_for(creds.credentials)
    if ck is None:
        raise HTTPException(401, "Invalid API key")
    return ck


async def _spend_client_budget(ck: ClientKey) -> None:
    """Client rpm applies to completions only — metadata/admin/dashboard
    polling must not eat the budget."""
    if not await state.limiter.try_acquire(f"client:{ck.name}:rpm", ck.rpm, MINUTE):
        raise HTTPException(429, f"Client rate limit exceeded ({ck.rpm} rpm)")


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return (STATIC_DIR / "index.html").read_text()


@app.post("/v1/chat/completions")
async def chat_completions(request: Request, ck: ClientKey = Depends(_auth)):
    await _spend_client_budget(ck)
    body = await request.json()
    try:
        provider, model = state.registry.resolve(body.get("model", ""))
    except KeyError as e:
        raise HTTPException(400, str(e))

    result = await dispatch(
        state.registry, state.metrics, state.client, provider, model,
        body, stream=bool(body.get("stream")),
    )
    if body.get("stream"):
        return StreamingResponse(_sse(result), media_type="text/event-stream")
    return JSONResponse(result)


async def _sse(gen):
    async for line in gen:
        yield f"{line}\n"


@app.get("/v1/models")
async def list_models(_: ClientKey = Depends(_auth)):
    return {"object": "list", "data": state.registry.list_models()}


@app.get("/health")
async def health():
    return {"status": "ok", "providers": list(state.registry.providers)}


@app.get("/admin/stats")
async def admin_stats(_: ClientKey = Depends(_auth)):
    providers = {}
    for name, cfg in state.registry.providers.items():
        providers[name] = {
            "base_url": cfg.base_url,
            "models": cfg.models,
            "fallback": cfg.fallback,
            "keys": await state.registry.pools[name].stats(),
        }
    return {
        "metrics": state.metrics.snapshot(),
        "providers": providers,
        "clients": [
            {
                "name": ck.name,
                "key": mask(ck.key),
                "rpm_limit": ck.rpm,
                "rpm_used": await state.limiter.usage(f"client:{ck.name}:rpm", MINUTE),
            }
            for ck in state.config.gateway.client_keys
        ],
        "backend": "redis" if state.config.gateway.redis_url else "memory",
        "default_provider": state.config.gateway.default_provider,
    }


@app.post("/admin/reload")
async def admin_reload(_: ClientKey = Depends(_auth)):
    old_limiter = state.limiter
    try:
        state.reload()
    except Exception as e:
        raise HTTPException(400, f"Config reload failed: {e}")
    if old_limiter is not state.limiter:
        await old_limiter.close()
    return {"status": "reloaded", "providers": list(state.registry.providers)}


# Legacy alias kept for old clients.
@app.get("/stats")
async def stats(_: ClientKey = Depends(_auth)):
    return {name: await pool.stats() for name, pool in state.registry.pools.items()}
