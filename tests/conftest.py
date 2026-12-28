"""Shared pytest fixtures for Phase A backend foundation tests."""

import pytest
from fastapi.testclient import TestClient

from app.config import reset_settings_cache
from app.main import create_app


@pytest.fixture(autouse=True)
def _reset_config_cache():
    """Ensure every test starts and ends with a clean Settings cache."""
    reset_settings_cache()
    yield
    reset_settings_cache()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Create a TestClient with startup DB init skipped for fast isolated tests."""
    monkeypatch.setattr("app.main.init_checkpointer", lambda: None)
    monkeypatch.setattr("app.main.close_checkpointer", lambda: None)
    monkeypatch.setattr("app.main.close_postgres_engine", lambda: None)
    monkeypatch.setattr("app.main.close_mongo_client", lambda: None)
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
