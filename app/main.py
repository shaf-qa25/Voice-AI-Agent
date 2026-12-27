import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.router import api_router
from app.config import get_settings
from app.graph.checkpointer import close_checkpointer, init_checkpointer
from app.graph.workflow import configure_langsmith_env

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("shramii.api")

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize LangSmith env & PostgresSaver pool on startup and close cleanly on shutdown."""
    ls_status = configure_langsmith_env()
    logger.info(
        "LangSmith initialized (active=%s, project=%s)",
        ls_status["tracing_active"],
        ls_status["project"],
    )
    if settings.database_url:
        try:
            init_checkpointer()
            logger.info("PostgresSaver checkpointer initialized.")
        except Exception as exc:
            logger.warning("PostgresSaver startup initialization skipped (%s).", type(exc).__name__)
    try:
        yield
    finally:
        close_checkpointer()
        logger.info("PostgresSaver checkpointer pool closed.")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Voice AI Agent API for home appliance repair scheduling. "
        "Note: Authentication is intentionally out of scope for this assignment prototype."
    ),
    lifespan=lifespan,
)

# Read frontend origins from environment — never wildcard with credentials
allowed_origins = [o for o in settings.cors_origin_list if o != "*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_request: Request, _exc: IntegrityError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "Database constraint conflict. The requested change could not be applied."},
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_error_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    logger.error("Database error: %s", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "A database error occurred while processing the request."},
    )


@app.exception_handler(ValueError)
async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc)},
    )


app.include_router(api_router)


@app.get("/", tags=["System"])
def root() -> dict[str, str]:
    """Basic root endpoint confirming service metadata."""
    return {
        "service": settings.app_name,
        "version": "1.0.0",
        "environment": settings.app_env,
        "status": "ok",
    }


@app.get("/health", tags=["System"])
def health_check() -> dict[str, object]:
    """Lightweight liveness check reporting configuration readiness (no secret values)."""
    return {
        "status": "healthy",
        "config": {
            "gemini_key_configured": bool(settings.google_api_key),
            "gemini_model": settings.gemini_model,
            "embedding_model": settings.gemini_embedding_model,
            "embedding_dim": settings.embedding_dim,
            "postgres_url_configured": bool(settings.database_url),
            "mongodb_uri_configured": bool(settings.mongodb_uri),
            "langsmith_key_configured": bool(settings.langsmith_api_key),
            "langsmith_tracing": settings.effective_langsmith_tracing,
        },
    }
