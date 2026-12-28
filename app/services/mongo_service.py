"""Resilient MongoDB Atlas document access service with graceful degradation."""

from datetime import datetime
import logging
from typing import Any

from pymongo import ASCENDING, DESCENDING
from pymongo.errors import PyMongoError

from app.db.mongo import (
    get_agent_decision_logs_collection,
    get_call_transcripts_collection,
    get_extracted_details_collection,
)

logger = logging.getLogger("shramii.services.mongo")


def _serialize_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert MongoDB ObjectId and datetime fields into JSON-safe values."""
    cleaned: dict[str, Any] = {}
    for key, value in doc.items():
        if key == "_id":
            cleaned["id"] = str(value)
        elif isinstance(value, datetime):
            cleaned[key] = value.isoformat()
        elif isinstance(value, dict):
            cleaned[key] = _serialize_doc(value)
        elif isinstance(value, list):
            cleaned[key] = [
                _serialize_doc(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned


class MongoDocumentService:
    """Read/write wrapper for call transcripts, extracted details, and decision logs.

    All read methods degrade gracefully (returning empty lists) when MongoDB Atlas
    is temporarily unavailable, preventing unhandled 500 crashes (BUG-16 fix).
    """

    def get_visit_transcripts(self, visit_id: int, *, limit: int = 100) -> list[dict[str, Any]]:
        try:
            docs = (
                get_call_transcripts_collection()
                .find({"visit_id": visit_id})
                .sort("created_at", ASCENDING)
                .limit(limit)
            )
            return [_serialize_doc(doc) for doc in docs]
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB transcript lookup skipped (%s).", type(exc).__name__)
            return []

    def get_visit_extracted_details(self, visit_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
        try:
            docs = (
                get_extracted_details_collection()
                .find({"visit_id": visit_id})
                .sort("created_at", DESCENDING)
                .limit(limit)
            )
            return [_serialize_doc(doc) for doc in docs]
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB extracted_details lookup skipped (%s).", type(exc).__name__)
            return []

    def get_visit_decision_logs(self, visit_id: int, *, limit: int = 100) -> list[dict[str, Any]]:
        try:
            docs = (
                get_agent_decision_logs_collection()
                .find({"visit_id": visit_id})
                .sort("created_at", DESCENDING)
                .limit(limit)
            )
            return [_serialize_doc(doc) for doc in docs]
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB decision_logs lookup skipped (%s).", type(exc).__name__)
            return []
