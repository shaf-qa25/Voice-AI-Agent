"""Regression tests for generalized Hindi, Hinglish, and free-form address extraction."""

from datetime import date

from app.schemas.calling import BookingContext, CustomerContext
from app.schemas.detail import DetailField
from app.services.detail_extractor import extract_address_area
from app.services.detail_service import DetailService

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)


def _initial_state(language: str = "hindi"):
    service = DetailService()
    return service, service.create_initial_state(
        call_id="addr-reg-test",
        customer=CustomerContext(
            customer_id=1,
            name="Test Customer",
            phone="+919876543210",
            preferred_language=language,
        ),
        booking=BookingContext(
            booking_id=10,
            booking_date=TARGET_DATE,
            current_status="scheduled",
            assigned_slot="09:00-11:00",
            appliance_type="AC",
        ),
        existing_appliance_type="AC",
    )


def test_extracts_city_from_hindi_live_in_statement() -> None:
    assert extract_address_area("मैं आज़मगढ़ में रहती हूँ।") == "आज़मगढ़"
    assert extract_address_area("Main Lucknow mein rehta hoon") == "Lucknow"
    assert extract_address_area("I live in Jaipur.") == "Jaipur"


def test_extracts_locality_city_when_last_asked_area() -> None:
    assert (
        extract_address_area("हीरापट्टी आजमगढ़।", last_asked_field=DetailField.ADDRESS_AREA)
        == "हीरापट्टी आजमगढ़"
    )


def test_extracts_freeform_house_block_address() -> None:
    assert extract_address_area("A 25 Ablock 60 Salimpura") == "A 25 Ablock 60 Salimpura"
    assert extract_address_area("B-14 Shastri Nagar") == "B-14 Shastri Nagar"


def test_does_not_treat_complaint_or_question_as_address() -> None:
    assert (
        extract_address_area(
            "बता तो दिया एड्रेस, अब कितनी बार बताऊँ?",
            last_asked_field=DetailField.ADDRESS_AREA,
        )
        is None
    )
    assert (
        extract_address_area(
            "after lunch maybe",
            last_asked_field=DetailField.ADDRESS_AREA,
        )
        is None
    )


def test_exact_production_azamgarh_conversation_preserves_details() -> None:
    service, state = _initial_state(language="hindi")

    # Turn 1: AC cooling issue
    t1 = service.process_turn(state, "मेरी एसी कूलिंग नहीं कर रही है", reference_date=REF_DATE)
    assert t1.state.details.appliance_type == "AC"
    assert t1.state.details.appliance_problem == "Not cooling"
    assert t1.state.last_asked_field == DetailField.ADDRESS_AREA

    # Turn 2: City context in Hindi
    t2 = service.process_turn(t1.state, "मैं आज़मगढ़ में रहती हूँ।", reference_date=REF_DATE)
    assert t2.state.details.address_area == "आज़मगढ़"
    assert t2.state.details.appliance_problem == "Not cooling"
    # Area is already known -> must ask ONLY for landmark, NOT area/address again
    assert t2.state.last_asked_field == DetailField.ADDRESS_LANDMARK
    assert "एरिया" not in (t2.next_question or "")
    assert "लैंडमार्क" in (t2.next_question or "")

    # Turn 3: Locality + city enriches address_area without losing prior details
    t3 = service.process_turn(t2.state, "हीरापट्टी आजमगढ़।", reference_date=REF_DATE)
    assert t3.state.details.appliance_problem == "Not cooling"
    assert "आज़मगढ़" in (t3.state.details.address_area or "")

    # Turn 4: Specific house/block/locality address is captured and preserved
    t4 = service.process_turn(t3.state, "A 25 Ablock 60 Salimpura", reference_date=REF_DATE)
    assert "A 25 Ablock 60 Salimpura" in (t4.state.details.address_area or "")
    assert "आज़मगढ़" in (t4.state.details.address_area or "")
    assert t4.state.last_asked_field == DetailField.ADDRESS_LANDMARK
    assert "area/address" not in (t4.next_question or "").lower()

    # Turn 5: Complaint does not overwrite already captured address
    t5 = service.process_turn(
        t4.state,
        "बता तो दिया एड्रेस, अब कितनी बार बताऊँ?",
        reference_date=REF_DATE,
    )
    assert "A 25 Ablock 60 Salimpura" in (t5.state.details.address_area or "")
    assert t5.state.details.appliance_problem == "Not cooling"


def test_landmark_followup_moves_to_date_and_slot() -> None:
    service, state = _initial_state(language="hinglish")

    t1 = service.process_turn(state, "AC cooling nahi kar raha", reference_date=REF_DATE)
    t2 = service.process_turn(t1.state, "A 25 Ablock 60 Salimpura", reference_date=REF_DATE)
    assert t2.state.details.address_area == "A 25 Ablock 60 Salimpura"
    assert t2.state.last_asked_field == DetailField.ADDRESS_LANDMARK

    t3 = service.process_turn(t2.state, "City Hospital ke paas", reference_date=REF_DATE)
    assert t3.state.details.address_area == "A 25 Ablock 60 Salimpura"
    assert t3.state.details.address_landmark == "Near City Hospital"
    assert t3.state.last_asked_field == DetailField.PREFERRED_DATE
