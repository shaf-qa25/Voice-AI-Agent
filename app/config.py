"""Centralized, validated application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`.

    Secret values must never be printed, logged, or returned in API responses.
    Use :meth:`safe_summary` whenever exposing configuration metadata.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Shramii Voice AI Agent"
    app_version: str = "2.0.0"
    app_env: Literal["development", "staging", "production", "test"] | str = "development"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: str = "http://localhost:5173"
    cors_origin_regex: str = ""

    # Google Gemini API
    google_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = Field(
        default=3072,
        ge=1,
        le=8192,
        description="Vector dimension matching Neon pgvector halfvec(3072) HNSW index.",
    )

    # Sarvam AI Voice API (STT/TTS)
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saarika:v2.5"
    sarvam_tts_model: str = "bulbul:v2"
    sarvam_tts_voice: str = "anushka"

    # Databases
    database_url: str = ""
    db_pool_size: int = Field(default=3, ge=1, le=20)
    db_max_overflow: int = Field(default=2, ge=0, le=20)
    mongodb_uri: str = ""
    mongodb_db_name: str = "shramii_voice_agent"
    mongodb_timeout_ms: int = Field(default=5000, ge=500, le=30000)

    # LangSmith Observability
    langsmith_tracing: bool = True
    langsmith_project: str = ""
    langsmith_api_key: str = ""
    langsmith_endpoint: str = ""
    langsmith_workspace_id: str = ""
    # Legacy LangChain v2 aliases (fallback only; never ANDed against LangSmith flag)
    langchain_tracing_v2: bool | None = None
    langchain_project: str = ""

    @field_validator(
        "google_api_key",
        "sarvam_api_key",
        "database_url",
        "mongodb_uri",
        "langsmith_api_key",
        "cors_origin_regex",
        mode="before",
    )
    @classmethod
    def _strip_whitespace(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("mongodb_db_name")
    @classmethod
    def _validate_mongo_db_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("MONGODB_DB_NAME must not be empty.")
        return cleaned

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def effective_langsmith_tracing(self) -> bool:
        """Return True when tracing is enabled and an API key is configured.

        Unlike v1 (BUG-15), disabling the legacy ``LANGCHAIN_TRACING_V2`` flag
        does not silently disable ``LANGSMITH_TRACING=true``.
        """
        enabled = bool(self.langsmith_tracing)
        if not self.langsmith_tracing and self.langchain_tracing_v2 is True:
            enabled = True
        return enabled and bool(self.langsmith_api_key)

    @property
    def effective_langsmith_project(self) -> str:
        return self.langsmith_project or self.langchain_project or "shramii-voice-ai-agent"

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins, stripping wildcards for credentialed requests."""
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip() and origin.strip() != "*"
        ]

    @property
    def effective_cors_origin_regex(self) -> str | None:
        return self.cors_origin_regex or None

    @property
    def voice_provider(self) -> str:
        return "sarvam" if self.sarvam_api_key else "browser_fallback"

    def safe_summary(self) -> dict[str, Any]:
        """Return non-sensitive configuration status safe for health checks and logs."""
        return {
            "app_name": self.app_name,
            "app_version": self.app_version,
            "environment": self.app_env,
            "debug": self.debug,
            "gemini_key_configured": bool(self.google_api_key),
            "gemini_model": self.gemini_model,
            "embedding_model": self.gemini_embedding_model,
            "embedding_dim": self.embedding_dim,
            "sarvam_key_configured": bool(self.sarvam_api_key),
            "voice_provider": self.voice_provider,
            "sarvam_stt_model": self.sarvam_stt_model,
            "sarvam_tts_model": self.sarvam_tts_model,
            "sarvam_tts_voice": self.sarvam_tts_voice,
            "postgres_url_configured": bool(self.database_url),
            "mongodb_uri_configured": bool(self.mongodb_uri),
            "mongodb_db_name": self.mongodb_db_name,
            "langsmith_key_configured": bool(self.langsmith_api_key),
            "langsmith_tracing": self.effective_langsmith_tracing,
            "langsmith_project": self.effective_langsmith_project,
            "cors_origins_count": len(self.cors_origin_list),
            "cors_origin_regex_configured": bool(self.effective_cors_origin_regex),
        }


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear the cached Settings instance (useful in tests)."""
    get_settings.cache_clear()
