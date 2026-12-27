from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.db.models import FinalSchedule, Technician
from app.schemas.api import TechnicianAvailabilityOut, TechnicianOut, TechnicianSlotStatus

router = APIRouter(prefix="/technicians", tags=["Technicians"])


def _parse_csv(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _to_tech_out(tech: Technician) -> TechnicianOut:
    return TechnicianOut(
        id=tech.id,
        name=tech.name,
        phone=tech.phone,
        skills=_parse_csv(tech.skills),
        available_slots=_parse_csv(tech.available_slots),
        is_active=tech.is_active,
    )


@router.get("", response_model=list[TechnicianOut])
def list_technicians(db: Session = Depends(get_db)) -> list[TechnicianOut]:
    rows = db.scalars(select(Technician).order_by(Technician.id)).all()
    return [_to_tech_out(r) for r in rows]


@router.get("/{technician_id}", response_model=TechnicianOut)
def get_technician(technician_id: int, db: Session = Depends(get_db)) -> TechnicianOut:
    tech = db.get(Technician, technician_id)
    if not tech:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Technician not found.")
    return _to_tech_out(tech)


@router.get("/{technician_id}/availability", response_model=TechnicianAvailabilityOut)
def get_technician_availability(
    technician_id: int,
    scheduled_date: date | None = Query(default=None, description="Defaults to tomorrow"),
    db: Session = Depends(get_db),
) -> TechnicianAvailabilityOut:
    tech = db.get(Technician, technician_id)
    if not tech:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Technician not found.")

    target_date = scheduled_date or (date.today() + timedelta(days=1))
    assigned_rows = db.scalars(
        select(FinalSchedule).where(
            FinalSchedule.technician_id == technician_id,
            FinalSchedule.scheduled_date == target_date,
            FinalSchedule.status == "assigned",
        )
    ).all()
    booked_map = {row.time_slot: row.visit_id for row in assigned_rows}

    slots = [
        TechnicianSlotStatus(
            time_slot=slot,
            available=(tech.is_active and slot not in booked_map),
            visit_id=booked_map.get(slot),
        )
        for slot in _parse_csv(tech.available_slots)
    ]
    return TechnicianAvailabilityOut(
        technician_id=tech.id,
        technician_name=tech.name,
        scheduled_date=target_date,
        skills=_parse_csv(tech.skills),
        slots=slots,
    )
