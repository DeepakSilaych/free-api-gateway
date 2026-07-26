"""FastAPI application entry point."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from . import bootstrap as bootstrap_module
from .api import router as api_router
from .db import dispose
from .dispatch import Dispatcher
from .key_pool import KeyPoolManager
from .middleware import (
    AuthMiddleware,
    Pipeline,
    RateLimitMiddleware,
    RoutingMiddleware,
    UsageRecorder,
)
from .ratelimit import RateLimiter, create_limiter
from .routing import default_chain
from .settings import get_settings

STATIC_DIR = Path(__file__).parent / "static"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("gateway")


class GatewayState:
    limiter: RateLimiter
    pool_manager: KeyPoolManager
    dispatcher: Dispatcher
    pipeline: Pipeline
    client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    log.info("Bootstrapping — DB=%s Redis=%s",
             settings.database_url.split('@')[-1], settings.redis_url or "memory")
    await bootstrap_module.bootstrap()

    state = GatewayState()
    state.limiter = create_limiter(settings.redis_url)
    state.pool_manager = KeyPoolManager(state.limiter)
    state.client = httpx.AsyncClient(timeout=settings.request_timeout)
    state.dispatcher = Dispatcher(state.client, state.pool_manager)
    state.pipeline = Pipeline([
        AuthMiddleware(),
        RateLimitMiddleware(state.limiter),
        RoutingMiddleware(default_chain()),
        UsageRecorder(),
    ])
    app.state.gateway = state
    log.info("Gateway ready")

    try:
        yield
    finally:
        await state.client.aclose()
        await state.limiter.close()
        await dispose()


app = FastAPI(title="LLM Gateway", version="0.3.0", lifespan=lifespan)
app.include_router(api_router)


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    idx = STATIC_DIR / "index.html"
    if not idx.exists():
        return HTMLResponse("<h1>LLM Gateway</h1><p>UI not built. Try /docs.</p>")
    return idx.read_text()


@app.get("/health")
async def health():
    return {"status": "ok"}
