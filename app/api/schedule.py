from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.agents.decision_agent import DecisionAgent
from app.api.dependencies import get_db, get_decision_agent
from app.db.models import Customer, FinalSchedule
from app.schemas.api import ScheduleBuildRequest, ScheduleItemOut
from app.schemas.decision import ScheduleBuildResult

router = APIRouter(prefix="/schedule", tags=["Schedule"])


@router.get("", response_model=list[ScheduleItemOut])
def get_schedule(
    scheduled_date: date | None = Query(default=None),
    technician_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
) -> list[ScheduleItemOut]:
    query = select(FinalSchedule).options(
        joinedload(FinalSchedule.technician),
        joinedload(FinalSchedule.visit),
    )
    if scheduled_date:
        query = query.where(FinalSchedule.scheduled_date == scheduled_date)
    if technician_id:
        query = query.where(FinalSchedule.technician_id == technician_id)

    rows = db.scalars(query.order_by(FinalSchedule.scheduled_date, FinalSchedule.time_slot, FinalSchedule.id)).all()
    if not rows:
        return []

    customer_ids = {r.customer_id for r in rows}
    customers = {
        c.id: c for c in db.scalars(select(Customer).where(Customer.id.in_(customer_ids))).all()
    }

    return [
        ScheduleItemOut(
            id=r.id,
            visit_id=r.visit_id,
            technician_id=r.technician_id,
            technician_name=r.technician.name if r.technician else None,
            customer_id=r.customer_id,
            customer_name=customers[r.customer_id].name if r.customer_id in customers else None,
            customer_phone=customers[r.customer_id].phone if r.customer_id in customers else None,
            appliance_type=r.visit.appliance_type if r.visit else None,
            scheduled_date=r.scheduled_date,
            time_slot=r.time_slot,
            assignment_source=r.assignment_source,
            status=r.status,
            decision_reason=r.decision_reason,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/build", response_model=ScheduleBuildResult)
def build_schedule(
    payload: ScheduleBuildRequest,
    db: Session = Depends(get_db),
    decision_agent: DecisionAgent = Depends(get_decision_agent),
) -> ScheduleBuildResult:
    """Trigger DecisionAgent scheduling idempotently for the given date."""
    return decision_agent.build_schedule(db, payload.scheduled_date)
