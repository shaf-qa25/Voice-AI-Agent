"""Unified deep health-check service for backend dependencies."""

import logging

from app.config import get_settings
from app.db.mongo import ping_mongo
from app.db.postgres import ping_postgres
from app.graph.checkpointer import is_checkpointer_initialized
from app.graph.workflow import configure_langsmith_env
from app.schemas.system import DeepHealthResponse, ServiceStatusMap

logger = logging.getLogger("shramii.services.health")


def check_system_health() -> DeepHealthResponse:
    """Check connectivity and configuration status for all dependencies without leaking secrets."""
    settings = get_settings()
    errors: dict[str, str] = {}

    pg_ok = False
    try:
        pg_ok = bool(ping_postgres())
    except Exception as exc:
        errors["postgres"] = type(exc).__name__
        logger.warning("PostgreSQL health check failed (%s).", type(exc).__name__)

    mongo_ok = False
    try:
        mongo_ok = bool(ping_mongo())
    except Exception as exc:
        errors["mongodb"] = type(exc).__name__
        logger.warning("MongoDB health check failed (%s).", type(exc).__name__)

    checkpointer_ok = False
    try:
        checkpointer_ok = bool(is_checkpointer_initialized())
    except Exception as exc:
        errors["checkpointer"] = type(exc).__name__
        logger.warning("Checkpointer health check failed (%s).", type(exc).__name__)

    ls_status = configure_langsmith_env()
    overall = "healthy" if (pg_ok and mongo_ok and checkpointer_ok) else "degraded"

    services = ServiceStatusMap(
        fastapi="ok",
        postgres="connected" if pg_ok else "unavailable",
        mongodb="connected" if mongo_ok else "unavailable",
        checkpointer="ready" if checkpointer_ok else "unavailable",
        gemini_api="configured" if settings.google_api_key else "not_configured",
        sarvam_voice_api="configured" if settings.sarvam_api_key else "not_configured",
        langsmith_tracing="enabled" if ls_status["tracing_active"] else "disabled",
    )

    return DeepHealthResponse(status=overall, services=services, errors=errors)
