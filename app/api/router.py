"""Root API router assembling all backend endpoints under /api."""

from fastapi import APIRouter

from app.api import (
    customers,
    human_review,
    rag,
    schedule,
    technicians,
    visits,
    voice,
    waiting_list,
    workflow,
    workflow_v2,
)
from app.schemas.system import DeepHealthResponse
from app.services.health import check_system_health

api_router = APIRouter(prefix="/api")

api_router.include_router(customers.router)
api_router.include_router(visits.router)
api_router.include_router(technicians.router)
api_router.include_router(waiting_list.router)
api_router.include_router(workflow.router)
api_router.include_router(workflow_v2.router)
api_router.include_router(voice.router)
api_router.include_router(schedule.router)
api_router.include_router(rag.router)
api_router.include_router(human_review.router)


@api_router.get("/health", tags=["System"], response_model=DeepHealthResponse)
def api_health() -> DeepHealthResponse:
    """Deep health check reporting live DB, checkpointer, Gemini, Sarvam, and LangSmith readiness."""
    return check_system_health()
