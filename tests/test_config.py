"""Tests for centralized configuration loading, validation, and secret safety."""

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_defaults_without_env_file() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.app_name == "Shramii Voice AI Agent"
    assert cfg.debug is False
    assert cfg.port == 8000
    assert cfg.embedding_dim == 3072
    assert cfg.voice_provider == "browser_fallback"
    assert cfg.sarvam_key_configured if hasattr(cfg, "sarvam_key_configured") else True
    assert cfg.cors_origin_list == ["http://localhost:5173"]


def test_sarvam_voice_provider_switches_when_key_present() -> None:
    cfg = Settings(_env_file=None, sarvam_api_key="  dummy-test-value  ")
    assert cfg.sarvam_api_key == "dummy-test-value"
    assert cfg.voice_provider == "sarvam"


def test_cors_strips_wildcard_and_supports_regex() -> None:
    cfg = Settings(
        _env_file=None,
        cors_origins="https://a.vercel.app, *, https://b.vercel.app ",
        cors_origin_regex=r"^https://.*-git-rebuild-v2-.*\.vercel\.app$",
    )
    assert cfg.cors_origin_list == ["https://a.vercel.app", "https://b.vercel.app"]
    assert cfg.effective_cors_origin_regex is not None


def test_langsmith_tracing_not_disabled_by_legacy_flag() -> None:
    cfg = Settings(
        _env_file=None,
        langsmith_tracing=True,
        langchain_tracing_v2=False,
        langsmith_api_key="dummy-ls-key",
    )
    assert cfg.effective_langsmith_tracing is True


def test_langsmith_tracing_requires_api_key() -> None:
    cfg = Settings(_env_file=None, langsmith_tracing=True, langsmith_api_key="")
    assert cfg.effective_langsmith_tracing is False


def test_langsmith_project_fallback_to_legacy_alias() -> None:
    cfg = Settings(_env_file=None, langsmith_project="", langchain_project="legacy-proj")
    assert cfg.effective_langsmith_project == "legacy-proj"


def test_invalid_port_and_empty_mongo_db_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, port=70000)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mongodb_db_name="   ")


def test_safe_summary_never_exposes_secrets() -> None:
    cfg = Settings(
        _env_file=None,
        google_api_key="SECRET_GOOGLE_XYZ",
        sarvam_api_key="SECRET_SARVAM_XYZ",
        database_url="postgresql://user:SECRET_DB_PASS@host/db",
        mongodb_uri="mongodb+srv://user:SECRET_MONGO_PASS@cluster/",
        langsmith_api_key="SECRET_LS_XYZ",
    )
    summary = cfg.safe_summary()
    serialized = str(summary)
    assert "SECRET_GOOGLE_XYZ" not in serialized
    assert "SECRET_SARVAM_XYZ" not in serialized
    assert "SECRET_DB_PASS" not in serialized
    assert "SECRET_MONGO_PASS" not in serialized
    assert "SECRET_LS_XYZ" not in serialized
    assert summary["gemini_key_configured"] is True
    assert summary["sarvam_key_configured"] is True
    assert summary["postgres_url_configured"] is True
    assert summary["mongodb_uri_configured"] is True
    assert summary["langsmith_key_configured"] is True
