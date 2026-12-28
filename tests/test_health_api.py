"""HTTP endpoint tests for root, liveness /health, deep /api/health, and safe errors."""

import pytest
from fastapi.testclient import TestClient

from app.schemas.system import DeepHealthResponse, ServiceStatusMap


def test_root_endpoint(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "version" in body


def test_liveness_health_does_not_leak_secrets(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    cfg = body["config"]
    assert "sarvam_key_configured" in cfg
    assert "gemini_key_configured" in cfg
    assert "sarvam_api_key" not in cfg
    assert "google_api_key" not in cfg
    assert "database_url" not in cfg
    assert "mongodb_uri" not in cfg


def test_api_health_endpoint_healthy(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    mocked = DeepHealthResponse(
        status="healthy",
        services=ServiceStatusMap(
            postgres="connected",
            mongodb="connected",
            checkpointer="ready",
            gemini_api="configured",
            sarvam_voice_api="configured",
            langsmith_tracing="enabled",
        ),
    )
    monkeypatch.setattr("app.api.router.check_system_health", lambda: mocked)

    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"
    assert resp.json()["services"]["sarvam_voice_api"] == "configured"


def test_api_health_endpoint_degraded(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    mocked = DeepHealthResponse(
        status="degraded",
        services=ServiceStatusMap(
            postgres="connected",
            mongodb="unavailable",
            checkpointer="ready",
            gemini_api="configured",
            sarvam_voice_api="configured",
            langsmith_tracing="enabled",
        ),
        errors={"mongodb": "ServerSelectionTimeoutError"},
    )
    monkeypatch.setattr("app.api.router.check_system_health", lambda: mocked)

    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "degraded"
    assert data["services"]["mongodb"] == "unavailable"
    assert data["errors"]["mongodb"] == "ServerSelectionTimeoutError"
