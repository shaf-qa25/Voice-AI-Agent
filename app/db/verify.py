"""Essential connectivity and schema verification for PostgreSQL and MongoDB."""

from sqlalchemy import func, inspect, select

from app.db.models import Base, Customer, Technician, Visit, WaitingListEntry
from app.db.mongo import init_mongo_collections, ping_mongo
from app.db.postgres import get_engine, get_session_factory, init_postgres_schema, ping_postgres


def verify_databases() -> None:
    print("1. Checking Neon PostgreSQL connection...")
    ping_postgres()
    init_postgres_schema()

    inspector = inspect(get_engine())
    tables = sorted(inspector.get_table_names())
    expected_tables = sorted(Base.metadata.tables.keys())
    print(f"   Tables present: {tables}")
    missing = set(expected_tables) - set(tables)
    if missing:
        raise RuntimeError(f"Missing PostgreSQL tables: {sorted(missing)}")

    unique_constraints = inspector.get_unique_constraints("final_schedule")
    print(f"   final_schedule unique constraints: {unique_constraints}")

    with get_session_factory()() as session:
        counts = {
            "customers": session.scalar(select(func.count()).select_from(Customer)),
            "technicians": session.scalar(select(func.count()).select_from(Technician)),
            "visits": session.scalar(select(func.count()).select_from(Visit)),
            "waiting_list": session.scalar(select(func.count()).select_from(WaitingListEntry)),
        }
    print(f"   Row counts: {counts}")

    print("2. Checking MongoDB Atlas connection...")
    ping_mongo()
    collections = init_mongo_collections()
    print(f"   Collections ensured: {collections}")
    print("All database checks passed!")


if __name__ == "__main__":
    verify_databases()
