"""FastAPI application factory with lifecycle hooks, CORS, and safe error handling."""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.router import api_router
from app.config import get_settings
from app.db.mongo import close_mongo_client
from app.db.postgres import close_postgres_engine
from app.graph.checkpointer import close_checkpointer, init_checkpointer
from app.graph.workflow import configure_langsmith_env

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("shramii.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize observability & checkpointer on startup; close all pools on shutdown."""
    settings = get_settings()
    ls_status = configure_langsmith_env()
    logger.info(
        "Starting %s v%s (env=%s, voice_provider=%s, langsmith_active=%s, project=%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
        settings.voice_provider,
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
        close_postgres_engine()
        close_mongo_client()
        logger.info("Shutdown complete: checkpointer, PostgreSQL engine, and MongoDB client closed.")


def _register_exception_handlers(app: FastAPI) -> None:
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

    @app.exception_handler(PyMongoError)
    async def pymongo_error_handler(_request: Request, exc: PyMongoError) -> JSONResponse:
        logger.error("MongoDB error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Document store is temporarily unavailable."},
        )

    @app.exception_handler(ValueError)
    async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(exc)},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected internal server error occurred."},
        )


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Shramii Voice AI Agent backend API for home appliance repair operations, "
            "multilingual voice calls, pgvector RAG, and LangGraph scheduling."
        ),
        debug=settings.debug,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.effective_cors_origin_regex,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    _register_exception_handlers(app)
    app.include_router(api_router)

    @app.get("/", tags=["System"])
    def root() -> dict[str, str]:
        """Basic root endpoint confirming service metadata."""
        return {
            "service": settings.app_name,
            "version": settings.app_version,
            "environment": settings.app_env,
            "status": "ok",
        }

    @app.get("/health", tags=["System"])
    def health_check() -> dict[str, object]:
        """Lightweight liveness check reporting non-sensitive config readiness."""
        current = get_settings()
        return {
            "status": "healthy",
            "config": current.safe_summary(),
        }

    return app


app = create_app()
