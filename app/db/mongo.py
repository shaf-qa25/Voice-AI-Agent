"""MongoDB Atlas client, collection accessors, and non-destructive health checks."""

from functools import lru_cache
import logging
from typing import Any

from pymongo import ASCENDING, MongoClient
from pymongo.collection import Collection
from pymongo.database import Database

from app.config import get_settings

logger = logging.getLogger("shramii.db.mongo")

REQUIRED_COLLECTIONS: tuple[str, ...] = (
    "call_transcripts",
    "extracted_details",
    "agent_decision_logs",
)


@lru_cache
def get_mongo_client() -> MongoClient[dict[str, Any]]:
    """Create and cache the PyMongo client for MongoDB Atlas."""
    settings = get_settings()
    if not settings.mongodb_uri:
        raise ValueError("MONGODB_URI is not configured in environment/.env")
    return MongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=settings.mongodb_timeout_ms,
        connectTimeoutMS=settings.mongodb_timeout_ms,
        socketTimeoutMS=settings.mongodb_timeout_ms,
    )


def get_mongo_db() -> Database[dict[str, Any]]:
    """Return the configured MongoDB database instance."""
    settings = get_settings()
    return get_mongo_client()[settings.mongodb_db_name]


def get_call_transcripts_collection() -> Collection[dict[str, Any]]:
    return get_mongo_db()["call_transcripts"]


def get_extracted_details_collection() -> Collection[dict[str, Any]]:
    return get_mongo_db()["extracted_details"]


def get_agent_decision_logs_collection() -> Collection[dict[str, Any]]:
    return get_mongo_db()["agent_decision_logs"]


def init_mongo_collections() -> list[str]:
    """Ensure required collections exist and create idempotent lookup indexes."""
    db = get_mongo_db()
    existing = set(db.list_collection_names())

    for name in REQUIRED_COLLECTIONS:
        if name not in existing:
            db.create_collection(name)

    db["call_transcripts"].create_index([("visit_id", ASCENDING), ("created_at", ASCENDING)])
    db["extracted_details"].create_index([("visit_id", ASCENDING), ("created_at", ASCENDING)])
    db["agent_decision_logs"].create_index([("visit_id", ASCENDING), ("agent_name", ASCENDING)])

    return list(REQUIRED_COLLECTIONS)


def verify_mongo_collections() -> dict[str, Any]:
    """Non-destructively inspect MongoDB Atlas collections and document counts."""
    db = get_mongo_db()
    existing = set(db.list_collection_names())
    missing = [name for name in REQUIRED_COLLECTIONS if name not in existing]
    counts: dict[str, int] = {}
    for name in REQUIRED_COLLECTIONS:
        if name in existing:
            counts[name] = db[name].estimated_document_count()
    return {
        "compatible": len(missing) == 0,
        "database_name": db.name,
        "required_collections": list(REQUIRED_COLLECTIONS),
        "existing_collections": sorted(c for c in existing if c in REQUIRED_COLLECTIONS),
        "missing_collections": missing,
        "estimated_counts": counts,
    }


def ping_mongo() -> bool:
    """Verify MongoDB Atlas connectivity with a ping command."""
    get_mongo_client().admin.command("ping")
    return True


def close_mongo_client() -> None:
    """Close the cached MongoDB client cleanly on shutdown."""
    if get_mongo_client.cache_info().currsize > 0:
        try:
            client = get_mongo_client()
            client.close()
        except Exception as exc:
            logger.warning("Error closing MongoDB client (%s).", type(exc).__name__)
        finally:
            get_mongo_client.cache_clear()
