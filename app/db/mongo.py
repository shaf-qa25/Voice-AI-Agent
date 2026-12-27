from functools import lru_cache
from typing import Any

from pymongo import ASCENDING, MongoClient
from pymongo.collection import Collection
from pymongo.database import Database

from app.config import get_settings

REQUIRED_COLLECTIONS = (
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
    return MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000)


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
    """Ensure required collections exist and create lightweight lookup indexes."""
    db = get_mongo_db()
    existing = set(db.list_collection_names())

    for name in REQUIRED_COLLECTIONS:
        if name not in existing:
            db.create_collection(name)

    db["call_transcripts"].create_index([("visit_id", ASCENDING), ("created_at", ASCENDING)])
    db["extracted_details"].create_index([("visit_id", ASCENDING), ("created_at", ASCENDING)])
    db["agent_decision_logs"].create_index([("visit_id", ASCENDING), ("agent_name", ASCENDING)])

    return list(REQUIRED_COLLECTIONS)


def ping_mongo() -> bool:
    """Verify MongoDB Atlas connectivity with a ping command."""
    get_mongo_client().admin.command("ping")
    return True
