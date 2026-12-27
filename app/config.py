from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "Shramii Voice AI Agent"
    app_env: str = "development"
    debug: bool = True
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "http://localhost:5173"

    # Gemini API
    google_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = Field(default=3072, description="Uses pgvector halfvec(3072) for HNSW indexing")

    # Databases
    database_url: str = ""
    mongodb_uri: str = ""
    mongodb_db_name: str = "shramii_voice_agent"

    # LangSmith
    langsmith_tracing: bool = True
    langsmith_project: str = "shramii-voice-ai-agent"
    langsmith_api_key: str = ""
    langsmith_endpoint: str = ""
    langsmith_workspace_id: str = ""
    langchain_tracing_v2: bool = True
    langchain_project: str = "shramii-voice-ai-agent"

    @property
    def effective_langsmith_tracing(self) -> bool:
        return bool(self.langsmith_tracing and self.langchain_tracing_v2 and self.langsmith_api_key)

    @property
    def effective_langsmith_project(self) -> str:
        return self.langsmith_project or self.langchain_project

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
