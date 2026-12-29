"""Resilient MongoDB Atlas document access service with graceful degradation."""

from datetime import datetime, timezone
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

_VALID_ROLES: frozenset[str] = frozenset({"agent", "customer", "system"})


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

    def append_call_message(
        self,
        *,
        call_id: str,
        message_id: str,
        visit_id: int | None = None,
        customer_id: int | None = None,
        role: str,
        content: str,
        timestamp: datetime | None = None,
        language: str | None = None,
        detected_intent: str | None = None,
        final_outcome: str | None = None,
        requires_human_review: bool | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Idempotently persist one conversation message in ``call_transcripts``.

        Uses an upsert keyed on ``(call_id, message_id)`` with ``$setOnInsert``
        so duplicate deliveries never overwrite or duplicate records. For strong
        idempotency under concurrent writers, back this collection with a unique
        compound index on ``(call_id, message_id)``.
        """
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")
        clean_message_id = message_id.strip() if isinstance(message_id, str) else ""
        if not clean_message_id:
            raise ValueError("message_id must be a non-empty string.")
        if visit_id is not None and (isinstance(visit_id, bool) or not isinstance(visit_id, int) or visit_id <= 0):
            raise ValueError("visit_id must be a positive integer.")
        if customer_id is not None and (isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id <= 0):
            raise ValueError("customer_id must be a positive integer.")
        if role not in _VALID_ROLES:
            raise ValueError("role must be one of: agent, customer, system.")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("content must be a non-empty string.")

        ts = timestamp or datetime.now(timezone.utc)
        doc: dict[str, Any] = {
            "call_id": clean_call_id,
            "message_id": clean_message_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "role": role,
            "content": content,
            "created_at": ts,
            "language": language,
            "detected_intent": detected_intent,
            "metadata": dict(metadata) if metadata is not None else {},
        }
        if final_outcome is not None:
            doc["final_outcome"] = final_outcome
        if requires_human_review is not None:
            doc["requires_human_review"] = bool(requires_human_review)

        try:
            result = get_call_transcripts_collection().update_one(
                {"call_id": clean_call_id, "message_id": clean_message_id},
                {"$setOnInsert": doc},
                upsert=True,
            )
            return {
                "call_id": clean_call_id,
                "message_id": clean_message_id,
                "inserted": result.upserted_id is not None,
                "id": str(result.upserted_id) if result.upserted_id is not None else None,
            }
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB append_call_message skipped (%s).", type(exc).__name__)
            return None

    def get_call_messages(self, call_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """Return ordered conversation messages for a specific ``call_id``."""
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")
        if not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer.")

        try:
            docs = (
                get_call_transcripts_collection()
                .find({"call_id": clean_call_id})
                .sort("created_at", ASCENDING)
                .limit(limit)
            )
            return [_serialize_doc(doc) for doc in docs]
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB call_id transcript lookup skipped (%s).", type(exc).__name__)
            return []

    def get_customer_transcripts(
        self,
        customer_id: int,
        *,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Return historical transcript records for a ``customer_id`` (newest first)."""
        if isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id <= 0:
            raise ValueError("customer_id must be a positive integer.")
        if not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer.")

        try:
            docs = (
                get_call_transcripts_collection()
                .find({"customer_id": customer_id})
                .sort("created_at", DESCENDING)
                .limit(limit)
            )
            return [_serialize_doc(doc) for doc in docs]
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB customer transcript lookup skipped (%s).", type(exc).__name__)
            return []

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

    def save_detail_snapshot(
        self,
        *,
        call_id: str,
        snapshot_id: str,
        visit_id: int | None = None,
        customer_id: int | None = None,
        turn_number: int,
        payload: dict[str, Any],
        agent_name: str = "detail_agent_v2",
        timestamp: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Idempotently save a Detail Agent or Fresh Intake snapshot in ``extracted_details``.

        Uses an upsert keyed on ``(call_id, snapshot_id)`` with ``$setOnInsert``
        so duplicate deliveries never overwrite or duplicate records. For strong
        idempotency under concurrent writers, back this collection with a unique
        compound index on ``(call_id, snapshot_id)``.
        """
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")
        clean_snapshot_id = snapshot_id.strip() if isinstance(snapshot_id, str) else ""
        if not clean_snapshot_id:
            raise ValueError("snapshot_id must be a non-empty string.")
        if visit_id is not None and (isinstance(visit_id, bool) or not isinstance(visit_id, int) or visit_id <= 0):
            raise ValueError("visit_id must be a positive integer.")
        if customer_id is not None and (isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id <= 0):
            raise ValueError("customer_id must be a positive integer.")
        if isinstance(turn_number, bool) or not isinstance(turn_number, int) or turn_number <= 0:
            raise ValueError("turn_number must be a positive integer.")

        ts = timestamp or datetime.now(timezone.utc)
        doc: dict[str, Any] = {
            **dict(payload),
            "call_id": clean_call_id,
            "snapshot_id": clean_snapshot_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "turn_number": turn_number,
            "agent_name": agent_name,
            "created_at": ts,
        }

        try:
            result = get_extracted_details_collection().update_one(
                {"call_id": clean_call_id, "snapshot_id": clean_snapshot_id},
                {"$setOnInsert": doc},
                upsert=True,
            )
            return {
                "call_id": clean_call_id,
                "snapshot_id": clean_snapshot_id,
                "inserted": result.upserted_id is not None,
                "id": str(result.upserted_id) if result.upserted_id is not None else None,
            }
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB save_detail_snapshot skipped (%s).", type(exc).__name__)
            return None

    def get_latest_intake_snapshot(self, call_id: str) -> dict[str, Any] | None:
        """Return the latest fresh conversational intake snapshot for ``call_id``."""
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")

        try:
            doc = (
                get_extracted_details_collection()
                .find_one(
                    {"call_id": clean_call_id, "agent_name": "fresh_intake_v2"},
                    sort=[("turn_number", DESCENDING), ("created_at", DESCENDING)],
                )
            )
            return _serialize_doc(doc) if isinstance(doc, dict) else None
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB latest intake snapshot lookup skipped (%s).", type(exc).__name__)
            return None

    def get_latest_detail_snapshot(self, call_id: str) -> dict[str, Any] | None:
        """Return the latest v2 Detail Agent snapshot for ``call_id`` (ignores legacy v1)."""
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")

        try:
            doc = (
                get_extracted_details_collection()
                .find_one(
                    {"call_id": clean_call_id, "agent_name": "detail_agent_v2"},
                    sort=[("turn_number", DESCENDING), ("created_at", DESCENDING)],
                )
            )
            return _serialize_doc(doc) if isinstance(doc, dict) else None
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB latest detail snapshot lookup skipped (%s).", type(exc).__name__)
            return None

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

    def save_decision_log(
        self,
        *,
        call_id: str,
        decision_id: str,
        visit_id: int | None = None,
        customer_id: int | None = None,
        payload: dict[str, Any],
        agent_name: str = "decision_agent_v2",
        timestamp: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Idempotently persist a Decision Agent or escalation log in ``agent_decision_logs``.

        Uses an upsert keyed on ``(call_id, decision_id)`` with ``$setOnInsert``
        and ``agent_name='decision_agent_v2'``. For strong concurrency safety,
        back this collection with a unique compound index on ``(call_id, decision_id)``.
        """
        clean_call_id = call_id.strip() if isinstance(call_id, str) else ""
        if not clean_call_id:
            raise ValueError("call_id must be a non-empty string.")
        clean_decision_id = decision_id.strip() if isinstance(decision_id, str) else ""
        if not clean_decision_id:
            raise ValueError("decision_id must be a non-empty string.")
        if visit_id is not None and (isinstance(visit_id, bool) or not isinstance(visit_id, int) or visit_id <= 0):
            raise ValueError("visit_id must be a positive integer.")
        if customer_id is not None and (isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id <= 0):
            raise ValueError("customer_id must be a positive integer.")

        ts = timestamp or datetime.now(timezone.utc)
        doc: dict[str, Any] = {
            **dict(payload),
            "call_id": clean_call_id,
            "decision_id": clean_decision_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "agent_name": agent_name,
            "created_at": ts,
        }

        try:
            result = get_agent_decision_logs_collection().update_one(
                {"call_id": clean_call_id, "decision_id": clean_decision_id},
                {"$setOnInsert": doc},
                upsert=True,
            )
            return {
                "call_id": clean_call_id,
                "decision_id": clean_decision_id,
                "inserted": result.upserted_id is not None,
                "id": str(result.upserted_id) if result.upserted_id is not None else None,
            }
        except (PyMongoError, ValueError) as exc:
            logger.warning("MongoDB save_decision_log skipped (%s).", type(exc).__name__)
            return None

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
