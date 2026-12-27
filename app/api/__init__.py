"""FastAPI API package mounted at /api."""

from app.api.router import api_router

__all__ = ["api_router"]
