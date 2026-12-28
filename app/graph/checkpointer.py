"""Lifecycle-managed PostgreSQL checkpointer for LangGraph (Neon compatible)."""

from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings


def normalize_psycopg_conninfo(raw_url: str) -> str:
    """Convert SQLAlchemy-style URL to a plain psycopg conninfo URI."""
    if raw_url.startswith("postgresql+psycopg://"):
        return raw_url.replace("postgresql+psycopg://", "postgresql://", 1)
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql://", 1)
    return raw_url


class PostgresCheckpointerManager:
    """Manages a small psycopg ConnectionPool and LangGraph PostgresSaver."""

    def __init__(self, max_size: int = 3) -> None:
        self._max_size = max_size
        self._pool: ConnectionPool[Any] | None = None
        self._saver: PostgresSaver | None = None

    def start(self) -> PostgresSaver:
        """Open connection pool and idempotently run checkpoint table migrations."""
        if self._saver is not None and self._pool is not None:
            return self._saver

        settings = get_settings()
        if not settings.database_url:
            raise RuntimeError("DATABASE_URL is not configured for PostgresSaver.")

        conninfo = normalize_psycopg_conninfo(settings.database_url)
        try:
            self._pool = ConnectionPool(
                conninfo=conninfo,
                min_size=1,
                max_size=self._max_size,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
                open=True,
                timeout=15.0,
            )
            self._saver = PostgresSaver(self._pool)
            self._saver.setup()
            return self._saver
        except Exception as exc:
            self.close()
            # Never leak connection string credentials in error messages
            raise RuntimeError(f"Failed to initialize PostgresSaver ({type(exc).__name__}).") from None

    @property
    def is_initialized(self) -> bool:
        """Return True if the connection pool and PostgresSaver are already initialized."""
        return self._saver is not None and self._pool is not None

    @property
    def saver(self) -> PostgresSaver:
        if self._saver is None:
            return self.start()
        return self._saver

    def close(self) -> None:
        """Cleanly close the underlying psycopg connection pool."""
        if self._pool is not None:
            try:
                self._pool.close()
            finally:
                self._pool = None
                self._saver = None


_manager = PostgresCheckpointerManager()


def is_checkpointer_initialized() -> bool:
    """Return checkpointer initialization status without triggering lazy setup/DDL."""
    return _manager.is_initialized


def init_checkpointer() -> PostgresSaver:
    """Initialize global PostgresSaver (called on FastAPI startup)."""
    return _manager.start()


def get_checkpointer() -> PostgresSaver:
    """Return active global PostgresSaver (initializing lazily if needed)."""
    return _manager.saver


def close_checkpointer() -> None:
    """Close global PostgresSaver connection pool (called on FastAPI shutdown)."""
    _manager.close()
