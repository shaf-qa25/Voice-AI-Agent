"""PostgreSQL (Neon) and MongoDB Atlas database layer."""

from app.db.models import (
    Base,
    CallResponse,
    Customer,
    FinalSchedule,
    Technician,
    Visit,
    WaitingListEntry,
)
from app.db.mongo import (
    get_agent_decision_logs_collection,
    get_call_transcripts_collection,
    get_extracted_details_collection,
    get_mongo_db,
    init_mongo_collections,
    ping_mongo,
)
from app.db.postgres import get_db, get_engine, get_session_factory, init_postgres_schema, ping_postgres

__all__ = [
    "Base",
    "CallResponse",
    "Customer",
    "FinalSchedule",
    "Technician",
    "Visit",
    "WaitingListEntry",
    "get_agent_decision_logs_collection",
    "get_call_transcripts_collection",
    "get_db",
    "get_engine",
    "get_extracted_details_collection",
    "get_mongo_db",
    "get_session_factory",
    "init_mongo_collections",
    "init_postgres_schema",
    "ping_mongo",
    "ping_postgres",
]
