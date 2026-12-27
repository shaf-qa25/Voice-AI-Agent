from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base


def _normalize_postgres_url(raw_url: str) -> str:
    """Ensure SQLAlchemy uses the psycopg 3 driver."""
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+psycopg://", 1)
    if raw_url.startswith("postgresql://") and "+psycopg" not in raw_url:
        return raw_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return raw_url


@lru_cache
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy 2.0 engine for Neon PostgreSQL."""
    settings = get_settings()
    if not settings.database_url:
        raise ValueError("DATABASE_URL is not configured in environment/.env")

    url = _normalize_postgres_url(settings.database_url)
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=2,
    )


def get_session_factory() -> sessionmaker[Session]:
    """Return a session factory bound to the PostgreSQL engine."""
    return sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def init_postgres_schema() -> None:
    """Create all six relational tables if they do not already exist."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)


def ping_postgres() -> bool:
    """Verify PostgreSQL connectivity with a lightweight SELECT 1."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
