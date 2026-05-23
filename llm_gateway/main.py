from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import StreamingResponse, JSONResponse, HTMLResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from .config import GATEWAY_API_KEY, DEFAULT_PROVIDER
from .registry import registry
from .rate_limiter import limiter
from .providers import forward_request

STATIC_DIR = Path(__file__).parent / "static"
security = HTTPBearer()
_html_cache: str | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    registry.load()
    for name, provider in registry.providers.items():
        limiter.configure(name, provider.rpm)
    global _html_cache
    raw = (STATIC_DIR / "index.html").read_text()
    _html_cache = raw.replace("__GATEWAY_KEY__", GATEWAY_API_KEY)
    yield


app = FastAPI(title="LLM Gateway", version="0.1.0", lifespan=lifespan)


def _auth(creds: HTTPAuthorizationCredentials = Depends(security)) -> str:
    if GATEWAY_API_KEY and creds.credentials != GATEWAY_API_KEY:
        raise HTTPException(401, "Invalid API key")
    return creds.credentials


@app.get("/", response_class=HTMLResponse)
async def playground():
    return _html_cache


@app.post("/v1/chat/completions")
async def chat_completions(request: Request, _: str = Depends(_auth)):
    body = await request.json()
    raw_model = body.get("model", "")

    try:
        provider, model = registry.resolve(raw_model, DEFAULT_PROVIDER)
    except KeyError as e:
        raise HTTPException(400, str(e))

    if not await limiter.acquire(provider.name, timeout=120.0):
        raise HTTPException(429, f"Rate limit exceeded for {provider.name}")

    body["model"] = model

    if body.get("stream", False):
        gen = forward_request(provider, body, stream=True)
        return StreamingResponse(_sse_wrap(gen), media_type="text/event-stream")

    return JSONResponse(await forward_request(provider, body, stream=False))


async def _sse_wrap(gen):
    async for line in gen:
        yield f"{line}\n"


@app.get("/v1/models")
async def list_models(_: str = Depends(_auth)):
    return {"object": "list", "data": registry.list_models()}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/stats")
async def stats(_: str = Depends(_auth)):
    return {
        name: limiter.stats(name)
        for name in registry.providers
    }
