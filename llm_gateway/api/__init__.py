"""Sub-routers for the FastAPI app."""
from fastapi import APIRouter

from . import anthropic, gemini, openai
from .admin import router as admin_router

router = APIRouter()
router.include_router(openai.router, tags=["openai"])
router.include_router(anthropic.router, tags=["anthropic"])
router.include_router(gemini.router, tags=["gemini"])
router.include_router(admin_router, prefix="/admin", tags=["admin"])
