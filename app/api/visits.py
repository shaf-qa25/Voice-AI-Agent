from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import get_db
from app.db.models import Visit
from app.schemas.api import VisitCustomerSummary, VisitListOut, VisitOut, VisitUpdate

router = APIRouter(prefix="/visits", tags=["Visits"])

ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "scheduled": {"confirmed", "cancelled", "rescheduled", "no_answer", "escalated", "do_not_call"},
    "confirmed": {"cancelled", "rescheduled", "escalated", "do_not_call"},
    "rescheduled": {"confirmed", "cancelled", "escalated", "do_not_call"},
    "no_answer": {"scheduled", "confirmed", "cancelled", "rescheduled", "escalated", "do_not_call"},
    "escalated": {"confirmed", "cancelled", "rescheduled", "do_not_call", "scheduled"},
    "cancelled": {"scheduled", "rescheduled"},
    "do_not_call": {"do_not_call"},
}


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


@router.get("", response_model=VisitListOut)
def list_visits(
    status_filter: str | None = Query(default=None, alias="status", max_length=30),
    scheduled_date: date | None = Query(default=None),
    customer_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> VisitListOut:
    query = select(Visit).options(joinedload(Visit.customer))
    count_query = select(func.count()).select_from(Visit)

    if status_filter:
        query = query.where(Visit.status == status_filter)
        count_query = count_query.where(Visit.status == status_filter)
    if scheduled_date:
        query = query.where(Visit.scheduled_date == scheduled_date)
        count_query = count_query.where(Visit.scheduled_date == scheduled_date)
    if customer_id:
        query = query.where(Visit.customer_id == customer_id)
        count_query = count_query.where(Visit.customer_id == customer_id)

    total = int(db.scalar(count_query) or 0)
    rows = db.scalars(query.order_by(Visit.id).limit(limit).offset(offset)).all()
    return VisitListOut(
        items=[_to_visit_out(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{visit_id}", response_model=VisitOut)
def get_visit(visit_id: int, db: Session = Depends(get_db)) -> VisitOut:
    visit = db.scalar(select(Visit).options(joinedload(Visit.customer)).where(Visit.id == visit_id))
    if not visit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")
    return _to_visit_out(visit)


@router.patch("/{visit_id}", response_model=VisitOut)
def update_visit(
    visit_id: int,
    payload: VisitUpdate,
    db: Session = Depends(get_db),
) -> VisitOut:
    visit = db.scalar(select(Visit).options(joinedload(Visit.customer)).where(Visit.id == visit_id))
    if not visit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")

    updates = payload.model_dump(exclude_unset=True)
    new_status = updates.get("status")
    if new_status and new_status != visit.status:
        allowed = ALLOWED_STATUS_TRANSITIONS.get(visit.status, set())
        if new_status not in allowed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Invalid status transition from '{visit.status}' to '{new_status}'.",
            )

    for field, value in updates.items():
        setattr(visit, field, value)

    if updates:
        db.commit()
        db.refresh(visit)
    return _to_visit_out(visit)
