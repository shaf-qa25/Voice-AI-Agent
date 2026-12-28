"""Reusable read/query service for Neon PostgreSQL operational records."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.db.models import Customer, FinalSchedule, Technician, Visit, WaitingListEntry


class PostgresDataService:
    """Stateless query helpers bound to a caller-provided SQLAlchemy Session.

    Phase A keeps all helpers strictly read-safe and compatible with existing tables.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_customers(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        language: str | None = None,
        do_not_call: bool | None = None,
    ) -> tuple[list[Customer], int]:
        stmt = select(Customer)
        count_stmt = select(func.count(Customer.id))

        if language:
            stmt = stmt.where(Customer.preferred_language == language)
            count_stmt = count_stmt.where(Customer.preferred_language == language)
        if do_not_call is not None:
            stmt = stmt.where(Customer.do_not_call == do_not_call)
            count_stmt = count_stmt.where(Customer.do_not_call == do_not_call)

        total = int(self.session.execute(count_stmt).scalar_one() or 0)
        items = list(
            self.session.execute(
                stmt.order_by(Customer.id.asc()).limit(limit).offset(offset)
            ).scalars().all()
        )
        return items, total

    def get_customer(self, customer_id: int) -> Customer | None:
        return self.session.get(Customer, customer_id)

    def list_visits(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        priority: str | None = None,
        scheduled_date: date | None = None,
    ) -> tuple[list[Visit], int]:
        stmt = select(Visit).options(joinedload(Visit.customer))
        count_stmt = select(func.count(Visit.id))

        if status:
            stmt = stmt.where(Visit.status == status)
            count_stmt = count_stmt.where(Visit.status == status)
        if priority:
            stmt = stmt.where(Visit.priority == priority)
            count_stmt = count_stmt.where(Visit.priority == priority)
        if scheduled_date:
            stmt = stmt.where(Visit.scheduled_date == scheduled_date)
            count_stmt = count_stmt.where(Visit.scheduled_date == scheduled_date)

        total = int(self.session.execute(count_stmt).scalar_one() or 0)
        items = list(
            self.session.execute(
                stmt.order_by(Visit.scheduled_date.asc(), Visit.time_slot.asc(), Visit.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars().all()
        )
        return items, total

    def get_visit(self, visit_id: int) -> Visit | None:
        stmt = select(Visit).options(joinedload(Visit.customer)).where(Visit.id == visit_id)
        return self.session.execute(stmt).scalar_one_or_none()

    def list_technicians(self, *, active_only: bool = False) -> list[Technician]:
        stmt = select(Technician)
        if active_only:
            stmt = stmt.where(Technician.is_active.is_(True))
        return list(self.session.execute(stmt.order_by(Technician.id.asc())).scalars().all())

    def list_waiting_list(self, *, status: str | None = None) -> list[WaitingListEntry]:
        stmt = select(WaitingListEntry).options(joinedload(WaitingListEntry.customer))
        if status:
            stmt = stmt.where(WaitingListEntry.status == status)
        return list(
            self.session.execute(
                stmt.order_by(WaitingListEntry.priority.desc(), WaitingListEntry.created_at.asc())
            ).scalars().all()
        )

    def list_schedule(self, *, scheduled_date: date | None = None) -> list[FinalSchedule]:
        stmt = select(FinalSchedule).options(
            joinedload(FinalSchedule.technician),
            joinedload(FinalSchedule.visit).joinedload(Visit.customer),
        )
        if scheduled_date:
            stmt = stmt.where(FinalSchedule.scheduled_date == scheduled_date)
        return list(
            self.session.execute(
                stmt.order_by(FinalSchedule.scheduled_date.asc(), FinalSchedule.time_slot.asc())
            ).scalars().all()
        )

    def get_table_counts(self) -> dict[str, int]:
        """Return safe row counts for core operational tables."""
        return {
            "customers": int(self.session.execute(select(func.count(Customer.id))).scalar_one() or 0),
            "technicians": int(self.session.execute(select(func.count(Technician.id))).scalar_one() or 0),
            "visits": int(self.session.execute(select(func.count(Visit.id))).scalar_one() or 0),
            "waiting_list": int(
                self.session.execute(select(func.count(WaitingListEntry.id))).scalar_one() or 0
            ),
            "final_schedule": int(
                self.session.execute(select(func.count(FinalSchedule.id))).scalar_one() or 0
            ),
        }
