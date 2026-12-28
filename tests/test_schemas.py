"""Tests for typed Pydantic schemas across common, system, and API contracts."""

import pytest
from pydantic import ValidationError

from app.schemas.api import CustomerUpdate, RagApiRequest, WorkflowTurnRequest
from app.schemas.common import PaginatedResponse, PaginationParams
from app.schemas.system import DeepHealthResponse, ServiceStatusMap


def test_pagination_validation() -> None:
    params = PaginationParams(limit=25, offset=10)
    assert params.limit == 25
    assert params.offset == 10

    with pytest.raises(ValidationError):
        PaginationParams(limit=0, offset=0)
    with pytest.raises(ValidationError):
        PaginationParams(limit=500, offset=0)
    with pytest.raises(ValidationError):
        PaginationParams(limit=10, offset=-1)


def test_paginated_response_generic() -> None:
    resp = PaginatedResponse[str](items=["a", "b"], total=2, limit=10, offset=0)
    assert resp.items == ["a", "b"]
    assert resp.total == 2


def test_deep_health_response_validation() -> None:
    services = ServiceStatusMap(
        postgres="connected",
        mongodb="connected",
        checkpointer="ready",
        gemini_api="configured",
        sarvam_voice_api="configured",
        langsmith_tracing="enabled",
    )
    resp = DeepHealthResponse(status="healthy", services=services)
    assert resp.status == "healthy"
    assert resp.errors == {}

    with pytest.raises(ValidationError):
        DeepHealthResponse(status="unknown", services=services)  # type: ignore[arg-type]


def test_customer_update_language_constraint() -> None:
    valid = CustomerUpdate(preferred_language="hinglish", do_not_call=True)
    assert valid.preferred_language == "hinglish"

    with pytest.raises(ValidationError):
        CustomerUpdate(preferred_language="french")  # type: ignore[arg-type]


def test_workflow_and_rag_request_validation() -> None:
    req = WorkflowTurnRequest(
        customer_id=1,
        visit_id=2,
        thread_id="thread-1",
        customer_input="Hello",
        input_type="free_text",
        language="hinglish",
    )
    assert req.visit_id == 2

    with pytest.raises(ValidationError):
        WorkflowTurnRequest(customer_id=0, visit_id=1, thread_id="t1")

    rag = RagApiRequest(question="AC gas refill cost?", top_k=3)
    assert rag.top_k == 3
    with pytest.raises(ValidationError):
        RagApiRequest(question="?", top_k=20)
