"""Tests for PostgreSQL and MongoDB connection helpers and non-destructive schema checks."""

from unittest.mock import MagicMock

import pytest

from app.config import Settings
from app.db.mongo import get_mongo_client, ping_mongo, verify_mongo_collections
from app.db.postgres import (
    EXPECTED_TABLES,
    get_engine,
    normalize_postgres_url,
    ping_postgres,
    verify_postgres_schema,
)


def test_normalize_postgres_url() -> None:
    assert normalize_postgres_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_postgres_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert (
        normalize_postgres_url("postgresql+psycopg://u:p@h/db")
        == "postgresql+psycopg://u:p@h/db"
    )


def test_get_engine_raises_when_database_url_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    get_engine.cache_clear()
    monkeypatch.setattr("app.db.postgres.get_settings", lambda: Settings(_env_file=None, database_url=""))
    with pytest.raises(ValueError, match="DATABASE_URL"):
        get_engine()


def test_get_mongo_client_raises_when_uri_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    get_mongo_client.cache_clear()
    monkeypatch.setattr("app.db.mongo.get_settings", lambda: Settings(_env_file=None, mongodb_uri=""))
    with pytest.raises(ValueError, match="MONGODB_URI"):
        get_mongo_client()


def test_ping_postgres_uses_select_1(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_conn = MagicMock()
    fake_engine = MagicMock()
    fake_engine.connect.return_value.__enter__.return_value = fake_conn
    monkeypatch.setattr("app.db.postgres.get_engine", lambda: fake_engine)
    assert ping_postgres() is True
    fake_conn.execute.assert_called_once()


def test_ping_mongo_runs_ping_command(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_client = MagicMock()
    monkeypatch.setattr("app.db.mongo.get_mongo_client", lambda: fake_client)
    assert ping_mongo() is True
    fake_client.admin.command.assert_called_once_with("ping")


def test_verify_postgres_schema_non_destructive(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_inspector = MagicMock()
    fake_inspector.get_table_names.return_value = list(EXPECTED_TABLES)
    fake_inspector.get_columns.return_value = [{"name": "id"}]

    fake_conn = MagicMock()
    fake_conn.execute.return_value.fetchone.return_value = ("halfvec(3072)",)
    fake_conn.execute.return_value.fetchall.return_value = [
        ("ix_knowledge_chunks_embedding_hnsw", "CREATE INDEX ... USING hnsw (...)")
    ]
    fake_engine = MagicMock()
    fake_engine.connect.return_value.__enter__.return_value = fake_conn

    monkeypatch.setattr("app.db.postgres.get_engine", lambda: fake_engine)
    monkeypatch.setattr("app.db.postgres.inspect", lambda _e: fake_inspector)

    report = verify_postgres_schema()
    assert report["compatible"] is True
    assert report["missing_tables"] == []
    assert report["knowledge_chunks_embedding_type"] == "halfvec(3072)"
    assert report["hnsw_index_present"] is True


def test_verify_mongo_collections_detects_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_db = MagicMock()
    fake_db.name = "shramii_voice_agent"
    fake_db.list_collection_names.return_value = ["call_transcripts", "extracted_details"]
    fake_db.__getitem__.return_value.estimated_document_count.return_value = 5
    monkeypatch.setattr("app.db.mongo.get_mongo_db", lambda: fake_db)

    report = verify_mongo_collections()
    assert report["compatible"] is False
    assert report["missing_collections"] == ["agent_decision_logs"]
    assert report["estimated_counts"]["call_transcripts"] == 5
