"""Shared FastAPI dependencies with a single cached LangGraph workflow instance."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Generator

from sqlalchemy.orm import Session

from app.agents.calling_agent import CallingAgent
from app.agents.decision_agent import DecisionAgent
from app.agents.detail_agent import DetailAgent
from app.db.postgres import get_db
from app.graph.checkpointer import get_checkpointer
from app.graph.workflow import VoiceAgentWorkflow
from app.rag.service import RAGService

# Request-scoped SQLAlchemy session proxy so one compiled LangGraph instance
# can serve concurrent FastAPI requests safely without rebuilding the graph.
_current_session: ContextVar[Session | None] = ContextVar("current_db_session", default=None)


class _ScopedSessionProxy:
    """Delegates SQLAlchemy Session calls to the active request's ContextVar session."""

    def _get(self) -> Session:
        sess = _current_session.get()
        if sess is None:
            raise RuntimeError("No active request DB session bound to workflow context.")
        return sess

    def __getattr__(self, name: str) -> Any:
        return getattr(self._get(), name)


@lru_cache
def get_rag_service() -> RAGService:
    return RAGService()


@lru_cache
def get_decision_agent() -> DecisionAgent:
    return DecisionAgent(persist_mongo=True)


@lru_cache
def _get_cached_workflow() -> VoiceAgentWorkflow:
    proxy_session: Any = _ScopedSessionProxy()
    return VoiceAgentWorkflow(
        session=proxy_session,
        calling_agent=CallingAgent(persist_mongo=True),
        detail_agent=DetailAgent(persist_mongo=True),
        rag_service=get_rag_service(),
        decision_agent=get_decision_agent(),
        checkpointer=get_checkpointer(),
        persist_mongo=True,
    )


@contextmanager
def workflow_with_session(session: Session) -> Generator[VoiceAgentWorkflow, None, None]:
    """Bind the request's SQLAlchemy session to the singleton LangGraph workflow."""
    token = _current_session.set(session)
    try:
        yield _get_cached_workflow()
    finally:
        _current_session.reset(token)


__all__ = [
    "get_db",
    "get_decision_agent",
    "get_rag_service",
    "workflow_with_session",
]
