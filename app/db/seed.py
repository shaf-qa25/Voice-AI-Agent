from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Customer, Technician, Visit, WaitingListEntry
from app.db.postgres import get_session_factory, init_postgres_schema

TOMORROW = date.today() + timedelta(days=1)

TECHNICIANS_DATA = [
    {
        "name": "Rajesh Kumar",
        "phone": "+919810000101",
        "skills": "AC,Refrigerator,Geyser",
        "available_slots": "09:00-11:00,11:00-13:00,14:00-16:00,16:00-18:00",
    },
    {
        "name": "Suresh Verma",
        "phone": "+919810000102",
        "skills": "Washing Machine,Microwave,Dishwasher",
        "available_slots": "09:00-11:00,11:00-13:00,14:00-16:00,16:00-18:00",
    },
    {
        "name": "Amit Sharma",
        "phone": "+919810000103",
        "skills": "AC,RO Water Purifier,Washing Machine,Refrigerator",
        "available_slots": "09:00-11:00,11:00-13:00,14:00-16:00,16:00-18:00",
    },
]

# 10 scheduled visits for tomorrow
VISITS_DATA = [
    {
        "customer_name": "Priya Nair",
        "phone": "+919820001001",
        "address": "Flat 402, Green Valley Apartments, Indiranagar",
        "landmark": "Near Metro Gate 2",
        "language": "english",
        "slot": "09:00-11:00",
        "appliance": "AC",
        "issue": "AC not cooling properly since yesterday",
    },
    {
        "customer_name": "Rohit Gupta",
        "phone": "+919820001002",
        "address": "12B, Shanti Nagar, Sector 14",
        "landmark": "Opposite City Hospital",
        "language": "hinglish",
        "slot": "09:00-11:00",
        "appliance": "Washing Machine",
        "issue": "Spin cycle mein bahut noise aa raha hai",
    },
    {
        "customer_name": "Sunita Devi",
        "phone": "+919820001003",
        "address": "House 55, Laxmi Colony",
        "landmark": "Shiv Mandir ke paas",
        "language": "hindi",
        "slot": "09:00-11:00",
        "appliance": "Refrigerator",
        "issue": "Fridge neeche se thanda nahi kar raha",
    },
    {
        "customer_name": "Vikram Mehta",
        "phone": "+919820001004",
        "address": "Tower C-701, Orchid Heights",
        "landmark": "Behind Central Mall",
        "language": "english",
        "slot": "11:00-13:00",
        "appliance": "Microwave",
        "issue": "Sparking sound when heating food",
    },
    {
        "customer_name": "Ananya Iyer",
        "phone": "+919820001005",
        "address": "24, Rose Garden Lane, Koramangala",
        "landmark": "Next to SBI Branch",
        "language": "english",
        "slot": "11:00-13:00",
        "appliance": "RO Water Purifier",
        "issue": "Water flow is very slow, filter service due",
    },
    {
        "customer_name": "Manoj Tiwari",
        "phone": "+919820001006",
        "address": "Gali 3, Patel Nagar",
        "landmark": "Near Hanuman Chowk",
        "language": "hinglish",
        "slot": "11:00-13:00",
        "appliance": "AC",
        "issue": "Indoor unit se paani tapak raha hai",
    },
    {
        "customer_name": "Kavita Joshi",
        "phone": "+919820001007",
        "address": "B-19, Sunrise Enclave",
        "landmark": "Near DPS School",
        "language": "hinglish",
        "slot": "14:00-16:00",
        "appliance": "Geyser",
        "issue": "Paani garam nahi ho raha",
    },
    {
        "customer_name": "Arjun Malhotra",
        "phone": "+919820001008",
        "address": "802, Skyline Towers, Whitefield",
        "landmark": "Above Reliance Smart",
        "language": "english",
        "slot": "14:00-16:00",
        "appliance": "Dishwasher",
        "issue": "Water not draining after wash cycle",
    },
    {
        "customer_name": "Deepak Yadav",
        "phone": "+919820001009",
        "address": "Plot 9, Kaveri Vihar",
        "landmark": "Petrol pump ke peeche",
        "language": "hindi",
        "slot": "16:00-18:00",
        "appliance": "Washing Machine",
        "issue": "Machine start nahi ho rahi",
    },
    {
        "customer_name": "Neha Kulkarni",
        "phone": "+919820001010",
        "address": "Flat 105, Silver Oak Residency",
        "landmark": "Near Apollo Pharmacy",
        "language": "hinglish",
        "slot": "16:00-18:00",
        "appliance": "Refrigerator",
        "issue": "Freezer mein zyada ice jam rahi hai",
    },
]

# 4 waiting-list customers
WAITING_LIST_DATA = [
    {
        "customer_name": "Karan Singh",
        "phone": "+919830002001",
        "address": "33, Maple Street, HSR Layout",
        "landmark": "Near BDA Complex",
        "language": "hinglish",
        "appliance": "AC",
        "issue": "Gas refill and servicing required",
        "preferred_slot": "09:00-11:00",
    },
    {
        "customer_name": "Meera Reddy",
        "phone": "+919830002002",
        "address": "Flat 208, Lotus Court",
        "landmark": "Opposite Big Bazaar",
        "language": "english",
        "appliance": "Washing Machine",
        "issue": "Door lock stuck after wash",
        "preferred_slot": "11:00-13:00",
    },
    {
        "customer_name": "Sanjay Dubey",
        "phone": "+919830002003",
        "address": "17, Ganga Nagar",
        "landmark": "Post office ke samne",
        "language": "hindi",
        "appliance": "RO Water Purifier",
        "issue": "Paani ka taste ajeeb aa raha hai",
        "preferred_slot": "14:00-16:00",
    },
    {
        "customer_name": "Pooja Bhatia",
        "phone": "+919830002004",
        "address": "D-45, Palm Meadows",
        "landmark": "Near Axis Bank ATM",
        "language": "english",
        "appliance": "Microwave",
        "issue": "Turntable not rotating",
        "preferred_slot": "16:00-18:00",
    },
]


def _get_or_create_customer(
    session: Session,
    *,
    name: str,
    phone: str,
    address: str,
    landmark: str | None,
    language: str,
) -> Customer:
    existing = session.scalar(select(Customer).where(Customer.phone == phone))
    if existing:
        return existing

    customer = Customer(
        name=name,
        phone=phone,
        address=address,
        landmark=landmark,
        preferred_language=language,
    )
    session.add(customer)
    session.flush()
    return customer


def seed_postgres(session: Session | None = None) -> dict[str, int]:
    """Idempotently seed 3 technicians, 10 visits for tomorrow, and 4 waiting-list entries."""
    owns_session = session is None
    if owns_session:
        init_postgres_schema()
        session = get_session_factory()()

    try:
        tech_created = 0
        for item in TECHNICIANS_DATA:
            exists = session.scalar(select(Technician).where(Technician.phone == item["phone"]))
            if not exists:
                session.add(Technician(**item))
                tech_created += 1

        visits_created = 0
        for item in VISITS_DATA:
            customer = _get_or_create_customer(
                session,
                name=item["customer_name"],
                phone=item["phone"],
                address=item["address"],
                landmark=item["landmark"],
                language=item["language"],
            )
            exists = session.scalar(
                select(Visit).where(
                    Visit.customer_id == customer.id,
                    Visit.scheduled_date == TOMORROW,
                    Visit.time_slot == item["slot"],
                )
            )
            if not exists:
                session.add(
                    Visit(
                        customer_id=customer.id,
                        scheduled_date=TOMORROW,
                        time_slot=item["slot"],
                        appliance_type=item["appliance"],
                        issue_description=item["issue"],
                    )
                )
                visits_created += 1

        waiting_created = 0
        for item in WAITING_LIST_DATA:
            customer = _get_or_create_customer(
                session,
                name=item["customer_name"],
                phone=item["phone"],
                address=item["address"],
                landmark=item["landmark"],
                language=item["language"],
            )
            exists = session.scalar(
                select(WaitingListEntry).where(
                    WaitingListEntry.customer_id == customer.id,
                    WaitingListEntry.preferred_date == TOMORROW,
                )
            )
            if not exists:
                session.add(
                    WaitingListEntry(
                        customer_id=customer.id,
                        appliance_type=item["appliance"],
                        issue_description=item["issue"],
                        preferred_date=TOMORROW,
                        preferred_slot=item["preferred_slot"],
                    )
                )
                waiting_created += 1

        session.commit()
        return {
            "technicians_added": tech_created,
            "visits_added": visits_created,
            "waiting_list_added": waiting_created,
        }
    except Exception:
        session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


if __name__ == "__main__":
    summary = seed_postgres()
    print(f"Seed complete for {TOMORROW.isoformat()}: {summary}")
