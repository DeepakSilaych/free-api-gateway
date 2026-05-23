from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from .config import PROVIDERS, GATEWAY_API_KEY, DEFAULT_PROVIDER, get_provider_for_model
from .rate_limiter import limiter
from .providers import forward_request


security = HTTPBearer()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    for name, cfg in PROVIDERS.items():
        limiter.configure(name, cfg["rpm"])
    yield


app = FastAPI(title="LLM Gateway", version="0.1.0", lifespan=lifespan)


def _auth(creds: HTTPAuthorizationCredentials = Depends(security)) -> str:
    if GATEWAY_API_KEY and creds.credentials != GATEWAY_API_KEY:
        raise HTTPException(401, "Invalid API key")
    return creds.credentials


def _resolve(model: str) -> tuple[str, str]:
    if "/" in model:
        provider, model_name = model.split("/", 1)
        return provider, model_name
    provider = get_provider_for_model(model)
    if provider:
        return provider, model
    return DEFAULT_PROVIDER, model


@app.post("/v1/chat/completions")
async def chat_completions(request: Request, _: str = Depends(_auth)):
    body = await request.json()
    model = body.get("model", PROVIDERS[DEFAULT_PROVIDER]["default_model"])
    stream = body.get("stream", False)

    provider, actual_model = _resolve(model)

    if provider not in PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")

    cfg = PROVIDERS[provider]
    if not cfg.get("api_key"):
        raise HTTPException(503, f"Provider {provider} not configured")

    if not await limiter.acquire(provider, timeout=120.0):
        raise HTTPException(429, f"Rate limit exceeded for {provider}")

    body["model"] = actual_model

    if stream:
        gen = forward_request(provider, body, stream=True)
        return StreamingResponse(
            _sse_wrap(gen), media_type="text/event-stream"
        )

    result = await forward_request(provider, body, stream=False)
    return JSONResponse(result)


async def _sse_wrap(gen):
    async for line in gen:
        yield f"{line}\n"


@app.get("/v1/models")
async def list_models(_: str = Depends(_auth)):
    data = []
    for name, cfg in PROVIDERS.items():
        if cfg.get("api_key"):
            data.append(
                {"id": f"{name}/{cfg['default_model']}", "object": "model", "owned_by": name}
            )
    return {"object": "list", "data": data}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/stats")
async def stats(_: str = Depends(_auth)):
    return {
        name: limiter.stats(name)
        for name in PROVIDERS
        if PROVIDERS[name].get("api_key")
    }
