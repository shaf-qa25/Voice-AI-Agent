from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import get_db
from app.db.models import WaitingListEntry
from app.schemas.api import WaitingListOut, WaitingListUpdate

router = APIRouter(prefix="/waiting-list", tags=["Waiting List"])


def _to_wl_out(entry: WaitingListEntry) -> WaitingListOut:
    return WaitingListOut(
        id=entry.id,
        customer_id=entry.customer_id,
        customer_name=entry.customer.name if entry.customer else None,
        customer_phone=entry.customer.phone if entry.customer else None,
        appliance_type=entry.appliance_type,
        issue_description=entry.issue_description,
        preferred_date=entry.preferred_date,
        preferred_slot=entry.preferred_slot,
        priority=entry.priority,
        status=entry.status,
        created_at=entry.created_at,
    )


@router.get("", response_model=list[WaitingListOut])
def list_waiting_list(
    status_filter: str | None = Query(default=None, alias="status", max_length=30),
    priority: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
) -> list[WaitingListOut]:
    query = select(WaitingListEntry).options(joinedload(WaitingListEntry.customer))
    if status_filter:
        query = query.where(WaitingListEntry.status == status_filter)
    if priority:
        query = query.where(WaitingListEntry.priority == priority)
    rows = db.scalars(query.order_by(WaitingListEntry.id)).all()
    return [_to_wl_out(r) for r in rows]


@router.get("/{entry_id}", response_model=WaitingListOut)
def get_waiting_list_entry(entry_id: int, db: Session = Depends(get_db)) -> WaitingListOut:
    entry = db.scalar(
        select(WaitingListEntry)
        .options(joinedload(WaitingListEntry.customer))
        .where(WaitingListEntry.id == entry_id)
    )
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waiting list entry not found.")
    return _to_wl_out(entry)


@router.patch("/{entry_id}", response_model=WaitingListOut)
def update_waiting_list_entry(
    entry_id: int,
    payload: WaitingListUpdate,
    db: Session = Depends(get_db),
) -> WaitingListOut:
    entry = db.scalar(
        select(WaitingListEntry)
        .options(joinedload(WaitingListEntry.customer))
        .where(WaitingListEntry.id == entry_id)
    )
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waiting list entry not found.")

    if entry.status == "assigned":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify an already assigned waiting-list entry.",
        )

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(entry, field, value)

    if updates:
        db.commit()
        db.refresh(entry)
    return _to_wl_out(entry)
