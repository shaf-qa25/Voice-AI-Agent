"""Tests for reusable health and database service classes."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from pymongo.errors import PyMongoError

from app.config import Settings
from app.services.health import check_system_health
from app.services.mongo_service import MongoDocumentService
from app.services.postgres_service import PostgresDataService


def test_health_service_reports_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.services.health.get_settings",
        lambda: Settings(_env_file=None, google_api_key="k", sarvam_api_key="s"),
    )
    monkeypatch.setattr("app.services.health.ping_postgres", lambda: True)
    monkeypatch.setattr("app.services.health.ping_mongo", lambda: True)
    monkeypatch.setattr("app.services.health.is_checkpointer_initialized", lambda: True)
    monkeypatch.setattr(
        "app.services.health.configure_langsmith_env",
        lambda: {"tracing_active": True, "project": "test"},
    )

    result = check_system_health()
    assert result.status == "healthy"
    assert result.services.postgres == "connected"
    assert result.services.mongodb == "connected"
    assert result.services.checkpointer == "ready"
    assert result.services.sarvam_voice_api == "configured"
    assert result.errors == {}


def test_health_service_reports_degraded_on_dependency_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.health.get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr("app.services.health.ping_postgres", lambda: True)

    def _boom() -> bool:
        raise RuntimeError("sensitive connection string must not leak")

    monkeypatch.setattr("app.services.health.ping_mongo", _boom)
    monkeypatch.setattr("app.services.health.is_checkpointer_initialized", lambda: False)
    monkeypatch.setattr(
        "app.services.health.configure_langsmith_env",
        lambda: {"tracing_active": False, "project": "test"},
    )

    result = check_system_health()
    assert result.status == "degraded"
    assert result.services.mongodb == "unavailable"
    assert result.services.checkpointer == "unavailable"
    assert result.errors == {"mongodb": "RuntimeError"}
    assert "sensitive" not in result.model_dump_json()


def test_health_service_does_not_initialize_checkpointer(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.graph import checkpointer as cp_mod

    start_called = False

    def _fail_if_called(_self) -> None:
        nonlocal start_called
        start_called = True
        raise AssertionError("check_system_health must not call PostgresCheckpointerManager.start()")

    fresh_manager = cp_mod.PostgresCheckpointerManager()
    monkeypatch.setattr(cp_mod, "_manager", fresh_manager)
    monkeypatch.setattr(cp_mod.PostgresCheckpointerManager, "start", _fail_if_called)
    monkeypatch.setattr("app.services.health.get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr("app.services.health.ping_postgres", lambda: True)
    monkeypatch.setattr("app.services.health.ping_mongo", lambda: True)
    monkeypatch.setattr(
        "app.services.health.configure_langsmith_env",
        lambda: {"tracing_active": False, "project": "test"},
    )

    result = check_system_health()
    assert start_called is False
    assert result.status == "degraded"
    assert result.services.checkpointer == "unavailable"
    assert result.errors == {}


def test_mongo_service_gracefully_degrades_on_pymongo_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail():
        raise PyMongoError("atlas unreachable")

    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", _fail)
    monkeypatch.setattr("app.services.mongo_service.get_extracted_details_collection", _fail)
    monkeypatch.setattr("app.services.mongo_service.get_agent_decision_logs_collection", _fail)

    svc = MongoDocumentService()
    assert svc.get_visit_transcripts(1) == []
    assert svc.get_visit_extracted_details(1) == []
    assert svc.get_visit_decision_logs(1) == []


def test_mongo_service_serializes_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    ts = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    fake_cursor = MagicMock()
    fake_cursor.sort.return_value = fake_cursor
    fake_cursor.limit.return_value = [{"_id": "abc123", "visit_id": 7, "created_at": ts}]
    fake_coll = MagicMock()
    fake_coll.find.return_value = fake_cursor
    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", lambda: fake_coll)

    docs = MongoDocumentService().get_visit_transcripts(7)
    assert len(docs) == 1
    assert docs[0]["id"] == "abc123"
    assert docs[0]["created_at"] == ts.isoformat()


def test_postgres_service_get_table_counts() -> None:
    fake_session = MagicMock()
    fake_session.execute.return_value.scalar_one.side_effect = [10, 3, 10, 4, 6]
    counts = PostgresDataService(fake_session).get_table_counts()
    assert counts == {
        "customers": 10,
        "technicians": 3,
        "visits": 10,
        "waiting_list": 4,
        "final_schedule": 6,
    }
