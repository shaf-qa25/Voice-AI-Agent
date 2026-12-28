"""Unit tests for B1 Step 3a MongoDB conversation transcript persistence."""

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import PyMongoError

from app.services.mongo_service import MongoDocumentService


class _FakeUpdateResult:
    def __init__(self, upserted_id: Any) -> None:
        self.upserted_id = upserted_id


class _FakeTranscriptCollection:
    """Minimal in-memory fake enforcing idempotent (call_id, message_id) upsert semantics."""

    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self._counter = 0

    def update_one(
        self,
        filter_doc: dict[str, Any],
        update_doc: dict[str, Any],
        *,
        upsert: bool = False,
    ) -> _FakeUpdateResult:
        for existing in self.docs:
            if (
                existing.get("call_id") == filter_doc.get("call_id")
                and existing.get("message_id") == filter_doc.get("message_id")
            ):
                return _FakeUpdateResult(upserted_id=None)

        if not upsert:
            return _FakeUpdateResult(upserted_id=None)

        self._counter += 1
        new_id = f"oid-{self._counter}"
        payload = dict(update_doc.get("$setOnInsert", {}))
        payload["_id"] = new_id
        self.docs.append(payload)
        return _FakeUpdateResult(upserted_id=new_id)


def test_append_call_message_inserts_successfully(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_coll = _FakeTranscriptCollection()
    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", lambda: fake_coll)
    ts = datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc)

    res = MongoDocumentService().append_call_message(
        call_id="call-001",
        message_id="msg-001",
        visit_id=10,
        customer_id=20,
        role="customer",
        content="Haan ji, confirm hai",
        timestamp=ts,
        language="hinglish",
        detected_intent="confirm",
        metadata={"dtmf_input": None},
    )

    assert res == {
        "call_id": "call-001",
        "message_id": "msg-001",
        "inserted": True,
        "id": "oid-1",
    }
    assert len(fake_coll.docs) == 1
    stored = fake_coll.docs[0]
    assert stored["call_id"] == "call-001"
    assert stored["message_id"] == "msg-001"
    assert stored["visit_id"] == 10
    assert stored["customer_id"] == 20
    assert stored["role"] == "customer"
    assert stored["content"] == "Haan ji, confirm hai"
    assert stored["created_at"] == ts
    assert stored["language"] == "hinglish"
    assert stored["detected_intent"] == "confirm"
    assert stored["metadata"] == {"dtmf_input": None}


def test_append_call_message_is_idempotent_for_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_coll = _FakeTranscriptCollection()
    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", lambda: fake_coll)
    svc = MongoDocumentService()

    first = svc.append_call_message(
        call_id="call-dup",
        message_id="msg-1",
        visit_id=1,
        customer_id=2,
        role="agent",
        content="Namaste!",
    )
    duplicate = svc.append_call_message(
        call_id="call-dup",
        message_id="msg-1",
        visit_id=1,
        customer_id=2,
        role="agent",
        content="Namaste! (retry)",
    )

    assert first is not None and first["inserted"] is True
    assert duplicate is not None and duplicate["inserted"] is False
    assert duplicate["id"] is None
    assert len(fake_coll.docs) == 1
    assert fake_coll.docs[0]["content"] == "Namaste!"


def test_get_call_messages_returns_chronological_order(monkeypatch: pytest.MonkeyPatch) -> None:
    t1 = datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 28, 13, 1, tzinfo=timezone.utc)
    fake_cursor = MagicMock()
    fake_cursor.sort.return_value = fake_cursor
    fake_cursor.limit.return_value = [
        {"_id": "a", "call_id": "call-1", "message_id": "m1", "role": "agent", "content": "Hi", "created_at": t1},
        {"_id": "b", "call_id": "call-1", "message_id": "m2", "role": "customer", "content": "Yes", "created_at": t2},
    ]
    fake_coll = MagicMock()
    fake_coll.find.return_value = fake_cursor
    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", lambda: fake_coll)

    msgs = MongoDocumentService().get_call_messages("call-1", limit=100)
    fake_coll.find.assert_called_once_with({"call_id": "call-1"})
    fake_cursor.sort.assert_called_once_with("created_at", ASCENDING)
    fake_cursor.limit.assert_called_once_with(100)
    assert [m["message_id"] for m in msgs] == ["m1", "m2"]
    assert msgs[0]["id"] == "a"
    assert msgs[0]["created_at"] == t1.isoformat()


def test_get_customer_transcripts_applies_limit_and_desc_sort(monkeypatch: pytest.MonkeyPatch) -> None:
    ts = datetime(2026, 12, 28, 13, 5, tzinfo=timezone.utc)
    fake_cursor = MagicMock()
    fake_cursor.sort.return_value = fake_cursor
    fake_cursor.limit.return_value = [
        {"_id": "c1", "customer_id": 42, "call_id": "call-9", "created_at": ts}
    ]
    fake_coll = MagicMock()
    fake_coll.find.return_value = fake_cursor
    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", lambda: fake_coll)

    docs = MongoDocumentService().get_customer_transcripts(42, limit=15)
    fake_coll.find.assert_called_once_with({"customer_id": 42})
    fake_cursor.sort.assert_called_once_with("created_at", DESCENDING)
    fake_cursor.limit.assert_called_once_with(15)
    assert len(docs) == 1
    assert docs[0]["id"] == "c1"


def test_mongo_errors_degrade_safely_without_leaking_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom():
        raise PyMongoError("mongodb+srv://user:SECRET_PASS@cluster unreachable")

    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", _boom)
    svc = MongoDocumentService()

    assert (
        svc.append_call_message(
            call_id="call-err",
            message_id="msg-err",
            visit_id=1,
            customer_id=2,
            role="customer",
            content="Hello",
        )
        is None
    )
    assert svc.get_call_messages("call-err") == []
    assert svc.get_customer_transcripts(2) == []


def test_invalid_inputs_raise_value_error() -> None:
    svc = MongoDocumentService()

    with pytest.raises(ValueError, match="call_id"):
        svc.append_call_message(
            call_id="   ",
            message_id="m1",
            visit_id=1,
            customer_id=1,
            role="agent",
            content="Hi",
        )
    with pytest.raises(ValueError, match="message_id"):
        svc.append_call_message(
            call_id="c1",
            message_id="",
            visit_id=1,
            customer_id=1,
            role="agent",
            content="Hi",
        )
    with pytest.raises(ValueError, match="visit_id"):
        svc.append_call_message(
            call_id="c1",
            message_id="m1",
            visit_id=0,
            customer_id=1,
            role="agent",
            content="Hi",
        )
    with pytest.raises(ValueError, match="customer_id"):
        svc.append_call_message(
            call_id="c1",
            message_id="m1",
            visit_id=1,
            customer_id=-5,
            role="agent",
            content="Hi",
        )
    for bad_bool in (True, False):
        with pytest.raises(ValueError, match="visit_id"):
            svc.append_call_message(
                call_id="c1",
                message_id="m1",
                visit_id=bad_bool,  # type: ignore[arg-type]
                customer_id=1,
                role="agent",
                content="Hi",
            )
        with pytest.raises(ValueError, match="customer_id"):
            svc.append_call_message(
                call_id="c1",
                message_id="m1",
                visit_id=1,
                customer_id=bad_bool,  # type: ignore[arg-type]
                role="agent",
                content="Hi",
            )
    with pytest.raises(ValueError, match="role"):
        svc.append_call_message(
            call_id="c1",
            message_id="m1",
            visit_id=1,
            customer_id=1,
            role="invalid",
            content="Hi",
        )
    with pytest.raises(ValueError, match="content"):
        svc.append_call_message(
            call_id="c1",
            message_id="m1",
            visit_id=1,
            customer_id=1,
            role="agent",
            content="   ",
        )
    with pytest.raises(ValueError, match="call_id"):
        svc.get_call_messages("   ")
    with pytest.raises(ValueError, match="limit"):
        svc.get_call_messages("c1", limit=0)
    with pytest.raises(ValueError, match="customer_id"):
        svc.get_customer_transcripts(0)
    for bad_bool in (True, False):
        with pytest.raises(ValueError, match="customer_id"):
            svc.get_customer_transcripts(bad_bool)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="limit"):
        svc.get_customer_transcripts(1, limit=-1)


def test_existing_visit_transcripts_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    ts = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
    fake_cursor = MagicMock()
    fake_cursor.sort.return_value = fake_cursor
    fake_cursor.limit.return_value = [{"_id": "v1", "visit_id": 7, "created_at": ts}]
    fake_coll = MagicMock()
    fake_coll.find.return_value = fake_cursor
    monkeypatch.setattr("app.services.mongo_service.get_call_transcripts_collection", lambda: fake_coll)

    docs = MongoDocumentService().get_visit_transcripts(7)
    assert len(docs) == 1
    assert docs[0]["id"] == "v1"
