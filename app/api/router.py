from fastapi import APIRouter

from app.api import (
    customers,
    human_review,
    rag,
    schedule,
    technicians,
    visits,
    waiting_list,
    workflow,
)
from app.config import get_settings
from app.db.mongo import ping_mongo
from app.db.postgres import ping_postgres
from app.graph.checkpointer import get_checkpointer
from app.graph.workflow import configure_langsmith_env

api_router = APIRouter(prefix="/api")

api_router.include_router(customers.router)
api_router.include_router(visits.router)
api_router.include_router(technicians.router)
api_router.include_router(waiting_list.router)
api_router.include_router(workflow.router)
api_router.include_router(schedule.router)
api_router.include_router(rag.router)
api_router.include_router(human_review.router)


@api_router.get("/health", tags=["System"])
def api_health() -> dict[str, object]:
    """Deep health check reporting live DB, checkpointer, Gemini, and LangSmith readiness."""
    settings = get_settings()

    pg_ok = False
    try:
        pg_ok = ping_postgres()
    except Exception:
        pg_ok = False

    mongo_ok = False
    try:
        mongo_ok = ping_mongo()
    except Exception:
        mongo_ok = False

    checkpointer_ok = False
    try:
        checkpointer_ok = get_checkpointer() is not None
    except Exception:
        checkpointer_ok = False

    ls_status = configure_langsmith_env()
    overall = "healthy" if (pg_ok and mongo_ok and checkpointer_ok) else "degraded"

    return {
        "status": overall,
        "services": {
            "fastapi": "ok",
            "postgres": "connected" if pg_ok else "unavailable",
            "mongodb": "connected" if mongo_ok else "unavailable",
            "checkpointer": "ready" if checkpointer_ok else "unavailable",
            "gemini_api": "configured" if settings.google_api_key else "not_configured",
            "langsmith_tracing": "enabled" if ls_status["tracing_active"] else "disabled",
        },
    }
