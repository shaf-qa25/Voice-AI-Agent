from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.agents.decision_agent import DecisionAgent
from app.api.dependencies import get_db, get_decision_agent
from app.db.models import Customer, Visit
from app.db.mongo import (
    get_agent_decision_logs_collection,
    get_call_transcripts_collection,
    get_extracted_details_collection,
)
from app.schemas.api import (
    HumanReviewDetailOut,
    HumanReviewResolveRequest,
    HumanReviewResolveResponse,
    HumanReviewSummaryOut,
    VisitCustomerSummary,
    VisitOut,
)

router = APIRouter(prefix="/human-review", tags=["Human Review"])


def _serialize_mongo_docs(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for doc in docs:
        copy = {k: v for k, v in doc.items() if k != "_id"}
        if "_id" in doc:
            copy["id"] = str(doc["_id"])
        if isinstance(copy.get("created_at"), datetime):
            copy["created_at"] = copy["created_at"].isoformat()
        cleaned.append(copy)
    return cleaned


def _latest_escalation_reason(visit_id: int) -> str | None:
    try:
        doc = get_agent_decision_logs_collection().find_one(
            {"visit_id": visit_id},
            sort=[("created_at", -1)],
        )
        if doc and doc.get("decision_reason"):
            return str(doc["decision_reason"])
    except Exception:
        return None
    return None


def _to_visit_out(visit: Visit) -> VisitOut:
    cust = (
        VisitCustomerSummary.model_validate(visit.customer, from_attributes=True)
        if visit.customer
        else None
    )
    return VisitOut(
        id=visit.id,
        customer_id=visit.customer_id,
        scheduled_date=visit.scheduled_date,
        time_slot=visit.time_slot,
        appliance_type=visit.appliance_type,
        issue_description=visit.issue_description,
        status=visit.status,
        priority=visit.priority,
        created_at=visit.created_at,
        updated_at=visit.updated_at,
        customer=cust,
    )


@router.get("", response_model=list[HumanReviewSummaryOut])
def list_escalated_cases(db: Session = Depends(get_db)) -> list[HumanReviewSummaryOut]:
    rows = db.scalars(
        select(Visit)
        .options(joinedload(Visit.customer))
        .where((Visit.status == "escalated") | (Visit.priority == "urgent"))
        .order_by(Visit.priority.desc(), Visit.updated_at.desc())
    ).all()
    return [
        HumanReviewSummaryOut(
            visit_id=v.id,
            customer_id=v.customer_id,
            customer_name=v.customer.name if v.customer else "Unknown",
            customer_phone=v.customer.phone if v.customer else "",
            appliance_type=v.appliance_type,
            scheduled_date=v.scheduled_date,
            time_slot=v.time_slot,
            priority=v.priority,
            status=v.status,
            escalation_reason=_latest_escalation_reason(v.id),
            updated_at=v.updated_at,
        )
        for v in rows
    ]


@router.get("/{visit_id}", response_model=HumanReviewDetailOut)
def get_human_review_detail(visit_id: int, db: Session = Depends(get_db)) -> HumanReviewDetailOut:
    visit = db.scalar(select(Visit).options(joinedload(Visit.customer)).where(Visit.id == visit_id))
    if not visit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")

    transcripts = _serialize_mongo_docs(
        list(get_call_transcripts_collection().find({"visit_id": visit_id}).sort("created_at", 1))
    )
    extractions = _serialize_mongo_docs(
        list(get_extracted_details_collection().find({"visit_id": visit_id}).sort("created_at", 1))
    )
    decisions = _serialize_mongo_docs(
        list(get_agent_decision_logs_collection().find({"visit_id": visit_id}).sort("created_at", 1))
    )
    latest_reason = decisions[-1].get("decision_reason") if decisions else None

    return HumanReviewDetailOut(
        visit=_to_visit_out(visit),
        escalation_reason=str(latest_reason) if latest_reason else None,
        call_transcripts=transcripts,
        extracted_details=extractions,
        decision_logs=decisions,
    )


@router.post("/{visit_id}/resolve", response_model=HumanReviewResolveResponse)
def resolve_human_review(
    visit_id: int,
    payload: HumanReviewResolveRequest,
    db: Session = Depends(get_db),
    decision_agent: DecisionAgent = Depends(get_decision_agent),
) -> HumanReviewResolveResponse:
    visit = db.get(Visit, visit_id)
    if not visit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")
    customer = db.get(Customer, visit.customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")

    now = datetime.now(timezone.utc)
    decision_outcome: str | None = None
    schedule_id: int | None = None

    if payload.action == "assign_slot":
        if not payload.technician_id or not payload.time_slot:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="technician_id and time_slot are required for assign_slot.",
            )
        decision = decision_agent.assign_specific_slot(
            db,
            visit_id=visit.id,
            technician_id=payload.technician_id,
            scheduled_date=visit.scheduled_date,
            time_slot=payload.time_slot,
            assignment_source="rescheduled",
            decision_reason=f"Human reviewer assigned: {payload.note}",
        )
        decision_outcome = decision.outcome
        schedule_id = decision.schedule_id
        if decision.outcome == "assigned":
            visit.status = "confirmed"
            visit.time_slot = payload.time_slot
            db.commit()
        message = decision.decision_reason
    elif payload.action == "cancel_visit":
        visit.status = "cancelled"
        db.commit()
        decision = decision_agent.process_visit(db, visit.id)
        decision_outcome = decision.outcome
        message = f"Visit cancelled by human reviewer. {decision.decision_reason}"
    elif payload.action == "mark_dnc":
        customer.do_not_call = True
        visit.status = "do_not_call"
        db.commit()
        message = "Customer marked Do-Not-Call and visit closed."
    elif payload.action == "close_resolved":
        visit.status = "confirmed"
        db.commit()
        message = f"Escalation resolved: {payload.note}"
    else:
        visit.status = "escalated"
        db.commit()
        message = f"Visit kept in human escalation queue: {payload.note}"

    # Audit every human resolution in MongoDB agent_decision_logs
    get_agent_decision_logs_collection().insert_one(
        {
            "visit_id": visit.id,
            "customer_id": customer.id,
            "agent_name": "human_reviewer",
            "outcome": payload.action,
            "decision_reason": payload.note,
            "visit_status_after": visit.status,
            "decision_outcome": decision_outcome,
            "schedule_id": schedule_id,
            "created_at": now,
        }
    )

    db.refresh(visit)
    return HumanReviewResolveResponse(
        visit_id=visit.id,
        action=payload.action,
        visit_status=visit.status,
        message=message,
        decision_outcome=decision_outcome,
        schedule_id=schedule_id,
    )
