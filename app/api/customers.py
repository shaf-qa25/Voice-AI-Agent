from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db
from app.db.models import Customer
from app.schemas.api import CustomerListOut, CustomerOut, CustomerUpdate

router = APIRouter(prefix="/customers", tags=["Customers"])


@router.get("", response_model=CustomerListOut)
def list_customers(
    search: str | None = Query(default=None, max_length=100, description="Search by name or phone"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> CustomerListOut:
    query = select(Customer)
    count_query = select(func.count()).select_from(Customer)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        cond = or_(Customer.name.ilike(pattern), Customer.phone.ilike(pattern))
        query = query.where(cond)
        count_query = count_query.where(cond)

    total = int(db.scalar(count_query) or 0)
    rows = db.scalars(query.order_by(Customer.id).limit(limit).offset(offset)).all()
    return CustomerListOut(
        items=[CustomerOut.model_validate(r, from_attributes=True) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: int, db: Session = Depends(get_db)) -> CustomerOut:
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    return CustomerOut.model_validate(customer, from_attributes=True)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: int,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
) -> CustomerOut:
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(customer, field, value)

    if updates:
        db.commit()
        db.refresh(customer)
    return CustomerOut.model_validate(customer, from_attributes=True)
