"""Neon PostgreSQL engine, session management, and non-destructive schema checks."""

from collections.abc import Generator
from functools import lru_cache
import logging
from typing import Any

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base

logger = logging.getLogger("shramii.db.postgres")

EXPECTED_TABLES: tuple[str, ...] = (
    "customers",
    "technicians",
    "visits",
    "waiting_list",
    "call_responses",
    "final_schedule",
    "knowledge_chunks",
)


def normalize_postgres_url(raw_url: str) -> str:
    """Ensure SQLAlchemy uses the psycopg 3 driver."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://") and "+psycopg" not in url:
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


@lru_cache
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy 2.0 engine for Neon PostgreSQL."""
    settings = get_settings()
    if not settings.database_url:
        raise ValueError("DATABASE_URL is not configured in environment/.env")

    url = normalize_postgres_url(settings.database_url)
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )


def get_session_factory() -> sessionmaker[Session]:
    """Return a session factory bound to the PostgreSQL engine."""
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def init_postgres_schema() -> None:
    """Create missing relational tables without altering or dropping existing ones."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine, checkfirst=True)


def verify_postgres_schema() -> dict[str, Any]:
    """Non-destructively verify expected tables, columns, vector dim, and HNSW index."""
    engine = get_engine()
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    missing_tables = [name for name in EXPECTED_TABLES if name not in existing_tables]

    table_columns: dict[str, list[str]] = {}
    for table in EXPECTED_TABLES:
        if table in existing_tables:
            table_columns[table] = [col["name"] for col in inspector.get_columns(table)]

    vector_type: str | None = None
    hnsw_index_present = False
    if "knowledge_chunks" in existing_tables:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT format_type(a.atttypid, a.atttypmod) AS col_type
                    FROM pg_attribute a
                    JOIN pg_class c ON c.oid = a.attrelid
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE c.relname = 'knowledge_chunks'
                      AND a.attname = 'embedding'
                      AND n.nspname = current_schema()
                    """
                )
            ).fetchone()
            if row:
                vector_type = str(row[0])

            idx_rows = conn.execute(
                text(
                    """
                    SELECT indexname, indexdef
                    FROM pg_indexes
                    WHERE tablename = 'knowledge_chunks'
                      AND schemaname = current_schema()
                    """
                )
            ).fetchall()
            hnsw_index_present = any("hnsw" in str(r[1]).lower() for r in idx_rows)

    return {
        "compatible": len(missing_tables) == 0,
        "expected_tables": list(EXPECTED_TABLES),
        "existing_tables": sorted(t for t in existing_tables if t in EXPECTED_TABLES),
        "missing_tables": missing_tables,
        "table_columns": table_columns,
        "knowledge_chunks_embedding_type": vector_type,
        "hnsw_index_present": hnsw_index_present,
    }


def ping_postgres() -> bool:
    """Verify PostgreSQL connectivity with a lightweight SELECT 1."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


def close_postgres_engine() -> None:
    """Dispose the cached SQLAlchemy engine cleanly on shutdown."""
    if get_engine.cache_info().currsize > 0:
        try:
            engine = get_engine()
            engine.dispose()
        except Exception as exc:
            logger.warning("Error disposing PostgreSQL engine (%s).", type(exc).__name__)
        finally:
            get_engine.cache_clear()
