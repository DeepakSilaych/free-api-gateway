"""Admin API — Bearer-token guarded CRUD for providers/keys/models/routes/
clients, plus read-only usage + live stats endpoints."""
from fastapi import APIRouter

from . import client_keys, live, models, provider_keys, providers, routes, usage

router = APIRouter()
router.include_router(providers.router)
router.include_router(provider_keys.router)
router.include_router(models.router)
router.include_router(routes.router)
router.include_router(client_keys.router)
router.include_router(usage.router)
router.include_router(live.router)
