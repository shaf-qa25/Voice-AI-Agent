"""Typed Pydantic schemas for health checks, configuration, and schema verification."""

from typing import Literal

from pydantic import BaseModel, Field

OverallHealthStatus = Literal["healthy", "degraded"]


class ServiceStatusMap(BaseModel):
    """Live readiness map for core backend services (no secrets)."""

    fastapi: str = "ok"
    postgres: str
    mongodb: str
    checkpointer: str
    gemini_api: str
    sarvam_voice_api: str
    langsmith_tracing: str


class SafeConfigSummary(BaseModel):
    """Non-sensitive configuration snapshot safe for HTTP responses."""

    app_name: str
    app_version: str
    environment: str
    debug: bool
    gemini_key_configured: bool
    gemini_model: str
    embedding_model: str
    embedding_dim: int
    sarvam_key_configured: bool
    voice_provider: str
    sarvam_stt_model: str
    sarvam_tts_model: str
    sarvam_tts_voice: str
    postgres_url_configured: bool
    mongodb_uri_configured: bool
    mongodb_db_name: str
    langsmith_key_configured: bool
    langsmith_tracing: bool
    langsmith_project: str
    cors_origins_count: int
    cors_origin_regex_configured: bool


class LivenessResponse(BaseModel):
    """Response payload for lightweight GET /health liveness probe."""

    status: Literal["healthy"] = "healthy"
    config: SafeConfigSummary


class DeepHealthResponse(BaseModel):
    """Response payload for GET /api/health deep dependency check."""

    status: OverallHealthStatus
    services: ServiceStatusMap
    errors: dict[str, str] = Field(default_factory=dict)


class PostgresSchemaCheck(BaseModel):
    """Non-destructive Neon PostgreSQL compatibility verification report."""

    compatible: bool
    expected_tables: list[str]
    existing_tables: list[str]
    missing_tables: list[str]
    knowledge_chunks_embedding_type: str | None = None
    hnsw_index_present: bool = False


class MongoSchemaCheck(BaseModel):
    """Non-destructive MongoDB Atlas compatibility verification report."""

    compatible: bool
    database_name: str
    required_collections: list[str]
    existing_collections: list[str]
    missing_collections: list[str]
    estimated_counts: dict[str, int] = Field(default_factory=dict)
