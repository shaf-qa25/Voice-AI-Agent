"""Unit tests for B1 Step 3b PostgreSQL calling persistence helpers (mocked sessions only)."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.db.models import CallResponse, Customer, Visit
from app.services.postgres_service import PostgresDataService


def _make_customer(*, customer_id: int = 10, do_not_call: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        id=customer_id,
        name="Aarav Sharma",
        phone="+919876543210",
        preferred_language="hinglish",
        do_not_call=do_not_call,
    )


def _make_visit(
    *,
    visit_id: int = 20,
    customer_id: int = 10,
    status: str = "scheduled",
    customer: SimpleNamespace | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=visit_id,
        customer_id=customer_id,
        scheduled_date=date(2026, 12, 30),
        time_slot="10:00-12:00",
        appliance_type="AC",
        priority="normal",
        status=status,
        customer=customer,
    )


def _mock_session_for(visit: SimpleNamespace | None, customer: SimpleNamespace | None) -> MagicMock:
    session = MagicMock()

    def _get(model: type, obj_id: int):
        if model is Visit:
            return visit if visit is not None and visit.id == obj_id else None
        if model is Customer:
            return customer if customer is not None and customer.id == obj_id else None
        return None

    def _refresh(obj: object) -> None:
        if isinstance(obj, CallResponse) and obj.id is None:
            obj.id = 99

    session.get.side_effect = _get
    session.refresh.side_effect = _refresh
    return session


def test_get_visit_call_context_success_and_missing() -> None:
    cust = _make_customer(customer_id=10, do_not_call=True)
    visit = _make_visit(visit_id=20, customer_id=10, status="confirmed", customer=cust)
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = visit

    ctx = PostgresDataService(session).get_visit_call_context(20)
    assert ctx == {
        "customer": {
            "id": 10,
            "name": "Aarav Sharma",
            "phone": "+919876543210",
            "preferred_language": "hinglish",
            "do_not_call": True,
        },
        "booking": {
            "id": 20,
            "booking_date": date(2026, 12, 30),
            "current_status": "confirmed",
            "assigned_slot": "10:00-12:00",
            "appliance_type": "AC",
            "priority": "normal",
        },
    }

    session.execute.return_value.scalar_one_or_none.return_value = None
    assert PostgresDataService(session).get_visit_call_context(999) is None


@pytest.mark.parametrize("bad_id", [0, -1, True, False])
def test_get_visit_call_context_rejects_invalid_ids(bad_id: object) -> None:
    session = MagicMock()
    with pytest.raises(ValueError, match="visit_id"):
        PostgresDataService(session).get_visit_call_context(bad_id)  # type: ignore[arg-type]
    session.execute.assert_not_called()


def test_record_calling_outcome_confirmed_and_cancelled() -> None:
    cust = _make_customer()
    visit = _make_visit(status="scheduled")
    session = _mock_session_for(visit, cust)

    res_conf = PostgresDataService(session).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="confirmed",
        attempt_number=1,
        dtmf_input="1",
        raw_message="Yes confirm",
    )
    assert res_conf["visit_status"] == "confirmed"
    assert res_conf["response_status"] == "confirmed"
    assert res_conf["call_response_id"] == 99
    assert visit.status == "confirmed"
    session.add.assert_called_once()
    session.commit.assert_called_once()

    cust2 = _make_customer()
    visit2 = _make_visit(status="scheduled")
    session2 = _mock_session_for(visit2, cust2)
    res_cancel = PostgresDataService(session2).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="cancelled",
        attempt_number=1,
        dtmf_input="2",
    )
    assert res_cancel["visit_status"] == "cancelled"
    assert visit2.status == "cancelled"


def test_record_calling_outcome_reschedule_preserves_visit_status() -> None:
    cust = _make_customer()
    visit = _make_visit(status="scheduled")
    session = _mock_session_for(visit, cust)

    res = PostgresDataService(session).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="reschedule_requested",
        attempt_number=1,
        dtmf_input="3",
        raw_message="Next week please",
    )
    assert res["response_status"] == "reschedule_requested"
    assert res["visit_status"] == "scheduled"
    assert visit.status == "scheduled"
    session.add.assert_called_once()
    session.commit.assert_called_once()


def test_record_calling_outcome_changed_mind_only_cancels_confirmed() -> None:
    # When currently confirmed -> transitions to cancelled
    cust1 = _make_customer()
    visit1 = _make_visit(status="confirmed")
    session1 = _mock_session_for(visit1, cust1)
    res1 = PostgresDataService(session1).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="changed_mind",
        attempt_number=2,
        raw_message="Won't be home",
    )
    assert res1["visit_status"] == "cancelled"
    assert visit1.status == "cancelled"

    # When NOT confirmed -> preserves existing status
    cust2 = _make_customer()
    visit2 = _make_visit(status="scheduled")
    session2 = _mock_session_for(visit2, cust2)
    res2 = PostgresDataService(session2).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="changed_mind",
        attempt_number=1,
    )
    assert res2["visit_status"] == "scheduled"
    assert visit2.status == "scheduled"


def test_record_calling_outcome_dnc_persists_and_never_resets() -> None:
    cust = _make_customer(do_not_call=False)
    visit = _make_visit(status="scheduled")
    session = _mock_session_for(visit, cust)

    res = PostgresDataService(session).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="do_not_call",
        attempt_number=1,
        raw_message="Do not call me again",
    )
    assert res["visit_status"] == "do_not_call"
    assert res["do_not_call"] is True
    assert cust.do_not_call is True
    assert visit.status == "do_not_call"

    # Existing DNC flag must never be cleared by a later call record
    res2 = PostgresDataService(session).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="confirmed",
        attempt_number=2,
        do_not_call=False,
    )
    assert res2["do_not_call"] is True
    assert cust.do_not_call is True


def test_record_calling_outcome_no_answer_and_invalid_input_escalation() -> None:
    cust = _make_customer()
    visit = _make_visit(status="scheduled")
    session = _mock_session_for(visit, cust)

    # Default no_answer
    res1 = PostgresDataService(session).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="no_answer",
        attempt_number=1,
    )
    assert res1["visit_status"] == "no_answer"

    # Escalated no_answer
    res2 = PostgresDataService(session).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="no_answer",
        attempt_number=3,
        visit_status="escalated",
    )
    assert res2["visit_status"] == "escalated"

    # Default invalid_input preserves existing status
    visit2 = _make_visit(status="scheduled")
    session2 = _mock_session_for(visit2, _make_customer())
    res3 = PostgresDataService(session2).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="invalid_input",
        attempt_number=1,
        dtmf_input="7",
    )
    assert res3["visit_status"] == "scheduled"

    # Escalated invalid_input
    res4 = PostgresDataService(session2).record_calling_outcome(
        visit_id=20,
        customer_id=10,
        response_status="invalid_input",
        attempt_number=3,
        dtmf_input="7",
        visit_status="escalated",
    )
    assert res4["visit_status"] == "escalated"


def test_record_calling_outcome_validation_errors_do_not_write() -> None:
    cust = _make_customer(customer_id=10)
    visit = _make_visit(visit_id=20, customer_id=10)
    session = _mock_session_for(visit, cust)
    svc = PostgresDataService(session)

    # Invalid / boolean IDs
    for bad in (0, -2, True, False):
        with pytest.raises(ValueError, match="visit_id"):
            svc.record_calling_outcome(
                visit_id=bad,  # type: ignore[arg-type]
                customer_id=10,
                response_status="confirmed",
                attempt_number=1,
            )
        with pytest.raises(ValueError, match="customer_id"):
            svc.record_calling_outcome(
                visit_id=20,
                customer_id=bad,  # type: ignore[arg-type]
                response_status="confirmed",
                attempt_number=1,
            )
        with pytest.raises(ValueError, match="attempt_number"):
            svc.record_calling_outcome(
                visit_id=20,
                customer_id=10,
                response_status="confirmed",
                attempt_number=bad,  # type: ignore[arg-type]
            )

    # Invalid response_status
    with pytest.raises(ValueError, match="response_status"):
        svc.record_calling_outcome(
            visit_id=20,
            customer_id=10,
            response_status="pending",
            attempt_number=1,
        )

    # DTMF longer than 10 chars rejected (not truncated)
    with pytest.raises(ValueError, match="dtmf_input"):
        svc.record_calling_outcome(
            visit_id=20,
            customer_id=10,
            response_status="invalid_input",
            attempt_number=1,
            dtmf_input="12345678901",
        )

    # Arbitrary visit_status override rejected
    with pytest.raises(ValueError, match="escalated"):
        svc.record_calling_outcome(
            visit_id=20,
            customer_id=10,
            response_status="no_answer",
            attempt_number=1,
            visit_status="confirmed",
        )

    # Escalated override rejected for non-escalation responses
    for resp_status in ("confirmed", "cancelled", "reschedule_requested", "changed_mind", "do_not_call"):
        with pytest.raises(ValueError, match="only valid"):
            svc.record_calling_outcome(
                visit_id=20,
                customer_id=10,
                response_status=resp_status,
                attempt_number=1,
                visit_status="escalated",
            )

    # Mismatched visit.customer_id
    other_cust = _make_customer(customer_id=999)
    mismatch_session = _mock_session_for(visit, other_cust)
    with pytest.raises(ValueError, match="does not belong"):
        PostgresDataService(mismatch_session).record_calling_outcome(
            visit_id=20,
            customer_id=999,
            response_status="confirmed",
            attempt_number=1,
        )

    session.commit.assert_not_called()
    mismatch_session.commit.assert_not_called()


def test_record_calling_outcome_rolls_back_and_reraises_on_error() -> None:
    cust = _make_customer()
    visit = _make_visit(status="scheduled")
    session = _mock_session_for(visit, cust)
    original_exc = SQLAlchemyError("connection lost")
    session.commit.side_effect = original_exc

    with pytest.raises(SQLAlchemyError) as exc_info:
        PostgresDataService(session).record_calling_outcome(
            visit_id=20,
            customer_id=10,
            response_status="confirmed",
            attempt_number=1,
        )

    assert exc_info.value is original_exc
    session.rollback.assert_called_once()


def test_record_calling_outcome_rolls_back_on_db_read_error() -> None:
    session = MagicMock()
    original_exc = SQLAlchemyError("read failed")
    session.get.side_effect = original_exc

    with pytest.raises(SQLAlchemyError) as exc_info:
        PostgresDataService(session).record_calling_outcome(
            visit_id=20,
            customer_id=10,
            response_status="confirmed",
            attempt_number=1,
        )

    assert exc_info.value is original_exc
    session.add.assert_not_called()
    session.commit.assert_not_called()
    session.rollback.assert_called_once()


def test_record_calling_outcome_rolls_back_on_refresh_failure_before_commit() -> None:
    cust = _make_customer()
    visit = _make_visit(status="scheduled")
    session = _mock_session_for(visit, cust)
    original_exc = SQLAlchemyError("refresh failed")
    session.refresh.side_effect = original_exc

    with pytest.raises(SQLAlchemyError) as exc_info:
        PostgresDataService(session).record_calling_outcome(
            visit_id=20,
            customer_id=10,
            response_status="confirmed",
            attempt_number=1,
        )

    assert exc_info.value is original_exc
    session.flush.assert_called_once()
    session.commit.assert_not_called()
    session.rollback.assert_called_once()
