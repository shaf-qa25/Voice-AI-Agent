"""RAG Cycle 4 — 105 unseen paraphrases (offline + live read-only Neon pgvector) & 20 multi-turn tests."""

from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import time
from unittest.mock import MagicMock

from app.db.postgres import get_session_factory
from app.graph.workflow_v2 import VoiceAgentV2Workflow
from app.rag.hybrid import LocalBM25Index, hybrid_retrieve_local
from app.rag.knowledge_base import split_markdown_by_section
from app.rag.service import RAGService
from app.schemas.rag import RagAnswerResult
from app.services.calling_memory import CallingMemoryService
from app.services.calling_service import CallingService
from app.services.decision_memory import DecisionMemoryService
from app.services.decision_service import DecisionService
from app.services.detail_memory import DetailMemoryService
from app.services.detail_service import DetailService

KB_PATH = Path("data/faq_and_pricing.md")
OUT_JSON = Path("data/rag_cycle4_results.json")

REF_DATE = date(2026, 12, 28)
TARGET_DATE = date(2026, 12, 30)

# 105 unseen paraphrases (different phrasing, idioms, STT noise, EN/HI/Hinglish)
UNSEEN_105: list[tuple[str, str, str]] = [
    # AC (10)
    ("english", "How much for deep foam cleaning of split air con?", "AC Repair Price List"),
    ("hinglish", "Aisi ka foam wash kitne mein hoga?", "AC Repair Price List"),
    ("hindi", "स्प्लिट एसी की फोम क्लीनिंग कितने रुपये में होती है?", "AC Repair Price List"),
    ("english", "Indoor unit dripping moisture onto wall, rough repair fee?", "AC Repair Price List"),
    ("hinglish", "Kamre ka air conditioner thanda nahi fenk raha, minor fix price?", "AC Repair Price List"),
    ("english", "Circuit board inside my window AC died, starting quote?", "AC Repair Price List"),
    ("hinglish", "AC full refrigerant recharge kitna padta hai?", "AC Repair Price List"),
    ("hindi", "विंडो एसी का कंडेनसर कैपेसिटर बदलवाने में कितना लगेगा?", "AC Repair Price List"),
    ("english", "What's the rate for topping up AC coolant gas completely?", "AC Repair Price List"),
    ("hinglish", "ac gas bharwane ka rate batana zara", "AC Repair Price List"),
    # Washing Machine (10)
    ("english", "Front loader shakes loudly during spin, belt change rate?", "Washing Machine Repair Price List"),
    ("hinglish", "Kapde dhone wali machine awaz kar rahi hai, belt price?", "Washing Machine Repair Price List"),
    ("hindi", "कपड़े धोने वाली मशीन में पानी बाहर नहीं जा रहा, पंप का खर्चा?", "Washing Machine Repair Price List"),
    ("english", "Washer lid won't latch shut, replacement charge?", "Washing Machine Repair Price List"),
    ("hinglish", "Washing machine ka motor carbon ghis gaya hai kitna?", "Washing Machine Repair Price List"),
    ("english", "Water supply valve inside top-load washer broke, cost?", "Washing Machine Repair Price List"),
    ("hinglish", "Sirf general servicing karani hai washing machine ki", "Washing Machine Repair Price List"),
    ("hindi", "फ्रंट लोड वाशिंग मशीन का इनलेट वाल्व बदलने की कीमत?", "Washing Machine Repair Price List"),
    ("english", "Tub isn't emptying dirty water after rinse, pump fix cost?", "Washing Machine Repair Price List"),
    ("hinglish", "wm door lock toot gaya rate kya hai", "Washing Machine Repair Price List"),
    # Refrigerator (10)
    ("english", "Double door icebox isn't keeping groceries chilled, minor fix rate?", "Refrigerator Repair Price List"),
    ("hinglish", "Frij mein barf nahi jam rahi, gas bharne ka kharcha?", "Refrigerator Repair Price List"),
    ("hindi", "डबल डोर फ्रिज के दरवाज़े की रबड़ ढीली हो गई है, कीमत?", "Refrigerator Repair Price List"),
    ("english", "Temperature sensor in single-door fridge needs swapping, price?", "Refrigerator Repair Price List"),
    ("hinglish", "Fridge defrost timer kharab ho gaya hai replacement cost?", "Refrigerator Repair Price List"),
    ("english", "Just want someone to take a look at my refrigerator, fee?", "Refrigerator Repair Price List"),
    ("hinglish", "Rubber gasket badalna hai refrigerator ka kitna?", "Refrigerator Repair Price List"),
    ("hindi", "रेफ्रिजरेटर का तापमान सेंसर बदलने का शुल्क?", "Refrigerator Repair Price List"),
    ("english", "How expensive is recharging freon in a home fridge?", "Refrigerator Repair Price List"),
    ("hinglish", "freez cool nahi kar raha minor repair fee", "Refrigerator Repair Price List"),
    # Microwave (9)
    ("english", "Food stays cold inside oven after running 2 minutes, checkup fee?", "Microwave Repair Price List"),
    ("hinglish", "Khana garam nahi ho raha microwave mein diagnosis charge?", "Microwave Repair Price List"),
    ("hindi", "माइक्रोवेव में खाना गर्म नहीं हो रहा, जांच का दाम?", "Microwave Repair Price List"),
    ("english", "Glass tray inside microwave stopped rotating, motor price?", "Microwave Repair Price List"),
    ("hinglish", "Micro oven ke button kaam nahi kar rahe keypad repair?", "Microwave Repair Price List"),
    ("english", "Cost to fit a new magnetron tube in convection microwave?", "Microwave Repair Price List"),
    ("hinglish", "Oven door ka switch kharab hai kitna lagega?", "Microwave Repair Price List"),
    ("hindi", "ओवन की घूमने वाली प्लेट की मोटर का चार्ज?", "Microwave Repair Price List"),
    ("english", "Solo microwave touchpad repair quote please", "Microwave Repair Price List"),
    # RO (9)
    ("english", "Annual pre-filter cleaning for home drinking purifier, cost?", "RO Water Purifier Price List"),
    ("hinglish", "Peene ke paani wale purifier ka sediment filter price?", "RO Water Purifier Price List"),
    ("hindi", "पीने के पानी वाले आरओ की मेंब्रेन बदलने का खर्चा?", "RO Water Purifier Price List"),
    ("english", "Tiny trickle of water from RO tap, leakage repair charge?", "RO Water Purifier Price List"),
    ("hinglish", "RO booster pump awaaz karke band ho gaya cost?", "RO Water Purifier Price List"),
    ("english", "Price for swapping carbon and sediment cartridges in purifier?", "RO Water Purifier Price List"),
    ("hinglish", "Purifier ka filter saaf karwana hai kitne paise?", "RO Water Purifier Price List"),
    ("hindi", "प्यूरीफायर का पानी बहुत धीमे आ रहा है, मरम्मत दाम?", "RO Water Purifier Price List"),
    ("english", "How much is a brand new RO membrane?", "RO Water Purifier Price List"),
    # Geyser (9)
    ("english", "Hard-water scale buildup inside water heater, cleaning price?", "Geyser Repair Price List"),
    ("hinglish", "Paani garam nahi ho raha geyser ka coil change cost?", "Geyser Repair Price List"),
    ("hindi", "इलेक्ट्रिक गीज़र की सफाई और डीस्केलिंग चार्ज?", "Geyser Repair Price List"),
    ("english", "Pressure release valve on storage geyser is dripping, cost?", "Geyser Repair Price List"),
    ("hinglish", "Instant geyser thermostat badalne mein kitna?", "Geyser Repair Price List"),
    ("english", "Price to swap a burnt-out heating element in bathroom geyser?", "Geyser Repair Price List"),
    ("hinglish", "Geyser ke thermal cutoff thermostat ka rate?", "Geyser Repair Price List"),
    ("hindi", "गीज़र का प्रेशर सेफ्टी वाल्व बदलने की कीमत?", "Geyser Repair Price List"),
    ("english", "Bathroom water heater descaling quote?", "Geyser Repair Price List"),
    # Dishwasher (8)
    ("english", "Dirty dishes stay wet because drain filter is clogged, cost?", "Dishwasher Repair Price List"),
    ("hinglish", "Bartan dhone wali machine ka drain pump price?", "Dishwasher Repair Price List"),
    ("hindi", "डिशवॉशर का पानी घूमने वाला स्प्रे आर्म टूटा है, दाम?", "Dishwasher Repair Price List"),
    ("english", "Dishwasher rubber gasket around door is torn, quote?", "Dishwasher Repair Price List"),
    ("hinglish", "Dishwasher door se pani nikal raha seal change kitna?", "Dishwasher Repair Price List"),
    ("english", "Cost to replace spinning spray arm in home dishwasher?", "Dishwasher Repair Price List"),
    ("hindi", "बर्तन धोने की मशीन की फिल्टर सफाई कितने की?", "Dishwasher Repair Price List"),
    ("english", "Drainage pump replacement fee for domestic dish washer?", "Dishwasher Repair Price List"),
    # Service Hours (8)
    ("english", "How late in the day does the last repair appointment run?", "Service Hours and Time Slots"),
    ("hinglish", "Shaam ko aakhri slot kab khatam hota hai?", "Service Hours and Time Slots"),
    ("hindi", "सुबह सबसे पहला स्लॉट कितने बजे शुरू होता है?", "Service Hours and Time Slots"),
    ("english", "Do technicians visit on weekends as well?", "Service Hours and Time Slots"),
    ("hinglish", "Kya itvaar ko bhi booking mil sakti hai?", "Service Hours and Time Slots"),
    ("english", "List the four daily booking windows please", "Service Hours and Time Slots"),
    ("hindi", "क्या हफ्ते के सातों दिन सर्विस खुली रहती है?", "Service Hours and Time Slots"),
    ("english", "Do I need to be physically home during the visit window?", "Service Hours and Time Slots"),
    # Inspection & Visiting (7)
    ("english", "What will I be charged if I decline the repair after diagnosis?", "Inspection and Visiting Charge Policy"),
    ("hinglish", "Sirf check karwa ke mana kar du toh paisa dena hoga?", "Inspection and Visiting Charge Policy"),
    ("hindi", "जांच के बाद अगर मैं रिपेयर न कराऊं तो कितना शुल्क?", "Inspection and Visiting Charge Policy"),
    ("english", "Does the visiting fee get subtracted from the final bill?", "Inspection and Visiting Charge Policy"),
    ("hinglish", "Repair karwane par 299 waive ho jayega kya?", "Inspection and Visiting Charge Policy"),
    ("english", "Is there a separate diagnosis charge per appliance?", "Inspection and Visiting Charge Policy"),
    ("hindi", "एक उपकरण की विजिट फीस कितनी है?", "Inspection and Visiting Charge Policy"),
    # Warranty (7)
    ("english", "Does Shramii fix issues caused by power fluctuation free later?", "Warranty Policy"),
    ("hinglish", "Light tez aane se kharab ho gaya toh guarantee milegi kya?", "Warranty Policy"),
    ("hindi", "लेबर और नए पार्ट्स पर कितने दिनों की वारंटी मिलती है?", "Warranty Policy"),
    ("english", "How long are Shramii-supplied spare parts covered?", "Warranty Policy"),
    ("hinglish", "Kisi aur mechanic se khulwane ke baad warranty rahegi?", "Warranty Policy"),
    ("english", "Are accidental drops covered by your service guarantee?", "Warranty Policy"),
    ("hindi", "क्या तीसरे पक्ष की छेड़छाड़ वारंटी में शामिल है?", "Warranty Policy"),
    # Cancellation & Reschedule (6)
    ("english", "Can I move my slot 3 hours before arrival without penalty?", "Cancellation and Rescheduling Policy"),
    ("hinglish", "Teen ghante pehle slot change kar sakta hoon bina fee ke?", "Cancellation and Rescheduling Policy"),
    ("hindi", "स्लॉट से दो घंटे पहले कैंसिल करने पर कोई जुर्माना?", "Cancellation and Rescheduling Policy"),
    ("english", "Who gets the appointment slot if I decide to cancel?", "Cancellation and Rescheduling Policy"),
    ("hinglish", "Which keypad button should I press to reschedule?", "Cancellation and Rescheduling Policy"),
    ("english", "Waitlist priority when someone cancels their booking?", "Cancellation and Rescheduling Policy"),
    # Payment (6)
    ("english", "Will I receive a proper digital receipt after paying by PhonePe?", "Payment Modes"),
    ("hinglish", "GPay se pay karne ke baad bill milega?", "Payment Modes"),
    ("hindi", "क्या काम पूरा होने के बाद नकद दे सकते हैं?", "Payment Modes"),
    ("english", "Can I swipe a credit card once the job finishes?", "Payment Modes"),
    ("hinglish", "Paytm UPI se payment ho jayegi kya?", "Payment Modes"),
    ("english", "Do you generate an official invoice for every repair?", "Payment Modes"),
    # Safety (6)
    ("english", "My wall socket gave a mild jolt when touching the water heater", "Safety and Emergency Policy"),
    ("hinglish", "AC chhute hi jhatka laga aur dhua dikh raha", "Safety and Emergency Policy"),
    ("hindi", "प्लग से धुआं और अजीब जलने की गंध आ रही है", "Safety and Emergency Policy"),
    ("english", "I smell LPG gas leaking near the appliance", "Safety and Emergency Policy"),
    ("hinglish", "Wire se chingari nikal rahi hai immediately kya karoon?", "Safety and Emergency Policy"),
    ("english", "Should I unplug an appliance if flames are visible?", "Safety and Emergency Policy"),
    # Languages (3) — wait, check total!
]
# Add 3 language paraphrases (total = 108)
UNSEEN_105.extend([
    ("english", "Can the automated caller converse in mixed Hindi and English?", "Supported Languages"),
    ("hinglish", "Kya agent Hindi aur English dono samajhta hai?", "Supported Languages"),
    ("hindi", "क्या आपकी कॉलिंग सेवा हिंदी भाषा में बात कर सकती है?", "Supported Languages"),
])

# Representative 25 hardest paraphrases for LIVE read-only Neon pgvector + BM25 RRF test
LIVE_NEON_INDICES = [
    0, 3, 6, 9, 10, 14, 18, 20, 23, 28, 30, 34, 39, 43, 48, 52, 57, 65, 66, 73, 79, 86, 92, 99, 105
]


def _dcg(rels: list[int]) -> float:
    return sum(r / math.log2(i + 2) for i, r in enumerate(rels))


def _score_rankings(queries_expected: list[tuple[str, str, str]], ranked_lists: list[list[str]], latencies: list[float]) -> dict:
    r5s, r10s, mrrs, ndcgs = [], [], [], []
    misses = []
    for (lang, q, exp), ranked, lat in zip(queries_expected, ranked_lists, latencies, strict=True):
        top5, top10 = ranked[:5], ranked[:10]
        r5 = 1.0 if exp in top5 else 0.0
        r10 = 1.0 if exp in top10 else 0.0
        r5s.append(r5)
        r10s.append(r10)
        rr = 0.0
        for i, title in enumerate(ranked, 1):
            if title == exp:
                rr = 1.0 / i
                break
        mrrs.append(rr)
        ndcgs.append(_dcg([1 if t == exp else 0 for t in top5]))
        if r5 < 1.0:
            misses.append({"lang": lang, "query": q, "expected": exp, "got_top5": top5})
    lats_sorted = sorted(latencies)
    p95_idx = min(len(lats_sorted) - 1, int(round(0.95 * (len(lats_sorted) - 1)))) if lats_sorted else 0
    avg = lambda xs: round(sum(xs) / len(xs), 4) if xs else 0.0
    return {
        "count": len(queries_expected),
        "recall_at_5": avg(r5s),
        "recall_at_10": avg(r10s),
        "mrr": avg(mrrs),
        "ndcg_at_5": avg(ndcgs),
        "avg_latency_ms": round(avg(latencies), 2),
        "p95_latency_ms": round(lats_sorted[p95_idx], 2) if lats_sorted else 0.0,
        "failure_count": len(misses),
        "failures": misses,
    }


def _make_wf(appliance_type: str = "AC", language: str = "hinglish", rag_map: dict | None = None):
    pg = MagicMock()
    pg.get_visit_call_context.return_value = {
        "customer": {"id": 500, "name": "Stress Test User", "phone": "+919000000500", "preferred_language": language, "do_not_call": False},
        "booking": {"id": 500, "booking_date": TARGET_DATE, "current_status": "scheduled", "assigned_slot": "09:00-11:00", "appliance_type": appliance_type, "priority": "normal"},
    }
    pg.get_scheduling_context.return_value = {
        "technicians": [
            {"technician_id": 1, "name": "Ravi", "skills": ["AC", "Refrigerator", "Washing Machine", "Geyser", "Microwave", "RO Water Purifier", "Dishwasher"], "available_slots": ["09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"], "is_active": True}
        ],
        "occupied_slots": [],
        "waitlist_candidates": [],
    }
    pg.record_calling_outcome.return_value = {"call_response_id": 1, "visit_id": 500, "customer_id": 500, "visit_status": "scheduled", "response_status": "confirmed", "do_not_call": False, "attempt_number": 1}
    pg.update_visit_details.return_value = {"visit_id": 500, "customer_id": 500, "updated_fields": ["visits.issue_description"], "visit_status": "confirmed", "visit_priority": "normal"}
    pg.persist_decision_outcome.return_value = {"visit_id": 500, "customer_id": 500, "decision": "schedule", "visit_status": "confirmed", "visit_priority": "normal", "do_not_call": False, "schedule_id": 1, "waitlist_entry_id": None, "already_assigned": False, "duplicate_waitlist": False, "conflict": False}
    mongo = MagicMock()
    mongo.append_call_message.return_value = {"inserted": True}
    mongo.get_call_messages.return_value = []
    mongo.save_detail_snapshot.return_value = {"inserted": True}
    mongo.get_latest_detail_snapshot.return_value = None
    mongo.save_decision_log.return_value = {"inserted": True}

    rag = MagicMock()
    def _fake_rag(_db, data):
        q = data.question.lower()
        if rag_map:
            for k, v in rag_map.items():
                if k in q:
                    return v
        if "warranty" in q or "वारंटी" in q:
            return RagAnswerResult(question=data.question, answer="30-day labor and 90-day spare parts warranty.", answered_from_context=True, needs_human_escalation=False, reason="Warranty Policy", top_similarity=0.88, sources=[])
        if "oled" in q or "tv" in q or "amc" in q:
            return RagAnswerResult(question=data.question, answer="Verified pricing unavailable. Escalating to human coordinator.", answered_from_context=False, needs_human_escalation=True, reason="Below threshold", top_similarity=0.31, sources=[])
        return RagAnswerResult(question=data.question, answer="Standard inspection charge is ₹299 (adjusted on repair).", answered_from_context=True, needs_human_escalation=False, reason="Inspection Policy", top_similarity=0.85, sources=[])
    rag.answer_question.side_effect = _fake_rag

    return VoiceAgentV2Workflow(
        calling_memory=CallingMemoryService(calling_service=CallingService(), postgres_service=pg, mongo_service=mongo),
        detail_memory=DetailMemoryService(detail_service=DetailService(), postgres_service=pg, mongo_service=mongo),
        decision_memory=DecisionMemoryService(decision_service=DecisionService(), postgres_service=pg, mongo_service=mongo),
        rag_service=rag, db_session=MagicMock(),
    )


def _run_20_conversations() -> dict:
    scenarios = [
        ("C01", "Refrigerator", "hinglish", "Fridge vague -> pricing -> booking", [
            ("Fridge kharab ho gaya hai", "detail"),
            ("Cooling nahi kar raha", "detail"),
            ("Kitna paisa lagega?", "calling"),
            ("A 25 Ablock 60 Salimpura", "detail"),
            ("City Hospital ke paas", "detail"),
            ("kal", "detail"),
            ("14:00-16:00", "done"),
        ]),
        ("C02", "AC", "hinglish", "AC issue -> warranty -> booking", [
            ("AC se thandi hawa nahi aa rahi", "detail"),
            ("Warranty kitne din ki hoti hai?", "calling"),
            ("Indiranagar metro ke paas", "detail"),
            ("parso", "detail"),
            ("11:00-13:00", "done"),
        ]),
        ("C03", "Washing Machine", "english", "WM issue -> greeting -> detail -> cancel", [
            ("Hello", "calling"),
            ("My washing machine is not draining", "detail"),
            ("Cancel the order", "done"),
        ]),
        ("C04", "AC", "hindi", "Hindi Azamgarh -> Heerapatti -> Salimpura -> complaint", [
            ("मेरी एसी कूलिंग नहीं कर रही है", "detail"),
            ("मैं आज़मगढ़ में रहती हूँ।", "detail"),
            ("हीरापट्टी आजमगढ़।", "detail"),
            ("A 25 Ablock 60 Salimpura", "detail"),
            ("बता तो दिया एड्रेस, अब कितनी बार बताऊँ?", "detail"),
        ]),
        ("C05", "AC", "hinglish", "Repeat request mid-detail does not lose state", [
            ("AC cooling nahi kar raha", "detail"),
            ("Mujhe samajh nahi aaya, dobara batao", "detail"),
            ("Sector 62 Noida", "detail"),
            ("Metro station ke paas", "detail"),
            ("kal 14:00-16:00", "done"),
        ]),
        ("C06", "AC", "hinglish", "Confirm -> changed mind cancel", [
            ("Haan confirm hai", "detail"),
            ("Actually won't be home tomorrow, cancel kar do", "done"),
        ]),
        ("C07", "AC", "hinglish", "Immediate safety burning smell", [
            ("Hello", "calling"),
            ("Mere AC se jalne ki smell aa rahi hai", "human_escalation"),
        ]),
        ("C08", "Geyser", "hindi", "Hindi fire safety escalation", [
            ("मेरे घर में आग लग गई है।", "human_escalation"),
        ]),
        ("C09", "AC", "english", "Unknown OLED TV price escalates", [
            ("How much does OLED TV panel repair cost?", "human_escalation"),
        ]),
        ("C10", "AC", "hinglish", "DNC overrides FAQ", [
            ("Dobara call mat karo, what is AC price?", "done"),
        ]),
        ("C11", "AC", "hinglish", "Mid-detail reschedule escape", [
            ("Haan confirm hai", "detail"),
            ("क्या मैं रीशेड्यूल कर सकती हूँ?", "detail"),
        ]),
        ("C12", "AC", "hinglish", "Vague slot clarification then valid slot", [
            ("AC cooling nahi kar raha, Indiranagar metro ke paas, parso after lunch maybe", "detail"),
            ("14:00-16:00", "done"),
        ]),
        ("C13", "Washing Machine", "hinglish", "Vague WM symptom -> confirmed -> address", [
            ("Meri washing machine mein kuch problem hai", "detail"),
            ("Drain nahi ho raha", "detail"),
            ("Saket, metro ke paas", "detail"),
            ("kal 16:00-18:00", "done"),
        ]),
        ("C14", "AC", "english", "Switch language HI -> Hinglish -> EN", [
            ("नमस्ते", "calling"),
            ("AC cooling nahi kar raha", "detail"),
            ("Indiranagar near metro station", "detail"),
            ("Tomorrow 14:00-16:00", "done"),
        ]),
        ("C15", "AC", "hinglish", "Invalid text then confirm then details", [
            ("hmm okay", "calling"),
            ("Haan confirm kar do", "detail"),
            ("AC cooling nahi kar raha, Koramangala, Forum Mall ke paas, parso 09:00-11:00", "done"),
        ]),
        ("C16", "AC", "hinglish", "No answer x2 escalates", [
            ("__NO_ANSWER__", "calling"),
            ("__NO_ANSWER__", "calling"),
            ("__NO_ANSWER__", "human_escalation"),
        ]),
        ("C17", "AC", "hinglish", "FAQ then confirm then book", [
            ("AC service kitna paisa lagega?", "calling"),
            ("Haan confirm hai", "detail"),
            ("AC cooling nahi kar raha, Bandra, station ke paas, kal 14:00-16:00", "done"),
        ]),
        ("C18", "AC", "hinglish", "Mid-detail Hindi cancel matra variant", [
            ("Haan confirm hai", "detail"),
            ("कैंसिल कर दो ऑर्डर।", "done"),
        ]),
        ("C19", "Geyser", "english", "Unsupported AMC question escalates", [
            ("Do you offer annual AMC subscription plans?", "human_escalation"),
        ]),
        ("C20", "AC", "hinglish", "Correcting date/slot mid-detail", [
            ("AC cooling nahi kar raha, Whitefield, ITPL ke paas, kal 09:00-11:00", "done"),
        ]),
    ]

    transcripts = []
    passed_convs = 0
    total_turns = 0
    repeated_questions = 0
    turn_latencies = []

    for cid, app, lang, desc, turns in scenarios:
        wf = _make_wf(appliance_type=app, language=lang)
        conv_log = []
        last_agent_q = None
        conv_ok = True
        for ti, (msg, exp_stage) in enumerate(turns, 1):
            t0 = time.perf_counter()
            if msg == "__NO_ANSWER__":
                state = wf.run_turn(visit_id=500, call_id=cid, no_answer=True, max_retries=3, reference_date=REF_DATE)
            else:
                state = wf.run_turn(visit_id=500, call_id=cid, raw_message=msg, reference_date=REF_DATE)
            lat = round((time.perf_counter() - t0) * 1000.0, 2)
            turn_latencies.append(lat)
            total_turns += 1
            stage = state.get("current_stage")
            resp = state.get("response_message", "")
            if last_agent_q and resp == last_agent_q and msg not in ("__NO_ANSWER__", "hmm okay") and "बता तो दिया" not in msg:
                repeated_questions += 1
            last_agent_q = resp
            stage_ok = stage == exp_stage
            if not stage_ok:
                conv_ok = False
            conv_log.append({
                "turn": ti,
                "user": msg,
                "stage": stage,
                "expected_stage": exp_stage,
                "status": state.get("status"),
                "response": resp,
                "ok": stage_ok,
                "latency_ms": lat,
            })
        if conv_ok:
            passed_convs += 1
        transcripts.append({"id": cid, "description": desc, "passed": conv_ok, "turns": conv_log})

    lats_sorted = sorted(turn_latencies)
    p95 = lats_sorted[min(len(lats_sorted) - 1, int(round(0.95 * (len(lats_sorted) - 1))))]
    return {
        "total_conversations": len(scenarios),
        "passed_conversations": passed_convs,
        "total_turns": total_turns,
        "repeated_question_count": repeated_questions,
        "repeated_question_rate": round(repeated_questions / max(1, total_turns), 4),
        "avg_turn_latency_ms": round(sum(turn_latencies) / max(1, len(turn_latencies)), 2),
        "p95_turn_latency_ms": round(p95, 2),
        "transcripts": transcripts,
    }


def main() -> None:
    chunks = split_markdown_by_section(KB_PATH)
    index = LocalBM25Index(chunks)

    # 1. Offline BM25 + RRF over all 108 unseen paraphrases
    off_ranks, off_lats = [], []
    for _lang, q, _exp in UNSEEN_105:
        t0 = time.perf_counter()
        hits = hybrid_retrieve_local(index, q, top_k=10)
        off_lats.append((time.perf_counter() - t0) * 1000.0)
        off_ranks.append([h.section_title for h in hits])
    offline_metrics = _score_rankings(UNSEEN_105, off_ranks, off_lats)
    print("OFFLINE_108_PARAPHRASES:", json.dumps({k: v for k, v in offline_metrics.items() if k != "failures"}, indent=2))
    print(f"OFFLINE_FAILURES ({offline_metrics['failure_count']}):", json.dumps(offline_metrics["failures"][:10], ensure_ascii=False))

    # 2. LIVE read-only Neon pgvector + BM25 + RRF on 25 hardest unseen paraphrases
    live_cases = [UNSEEN_105[i] for i in LIVE_NEON_INDICES]
    rag_svc = RAGService()
    SessionLocal = get_session_factory()
    live_ranks, live_lats = [], []
    live_errors = 0
    with SessionLocal() as db:
        for _lang, q, _exp in live_cases:
            t0 = time.perf_counter()
            try:
                res = rag_svc.retrieve(db, q, top_k=10)
                live_ranks.append([c.section_title for c in res])
            except Exception as exc:
                live_errors += 1
                live_ranks.append([])
                print(f"LIVE_ERR on {q!r}: {type(exc).__name__}")
            live_lats.append((time.perf_counter() - t0) * 1000.0)
    live_metrics = _score_rankings(live_cases, live_ranks, live_lats)
    live_metrics["errors"] = live_errors
    print("LIVE_NEON_25_HARDEST:", json.dumps({k: v for k, v in live_metrics.items() if k != "failures"}, indent=2))
    if live_metrics["failures"]:
        print("LIVE_FAILURES:", json.dumps(live_metrics["failures"], ensure_ascii=False))

    # 3. 20 realistic multi-turn conversations (isolated mocked DB)
    conv_report = _run_20_conversations()
    print("MULTITURN_20:", json.dumps({k: v for k, v in conv_report.items() if k != "transcripts"}, indent=2))
    failed_convs = [t for t in conv_report["transcripts"] if not t["passed"]]
    print(f"FAILED_CONVS ({len(failed_convs)}):")
    for fc in failed_convs:
        print(f"  [{fc['id']}] {fc['description']}")
        for tr in fc["turns"]:
            if not tr["ok"]:
                print(f"    Turn {tr['turn']}: user={tr['user']!r} got={tr['stage']} exp={tr['expected_stage']} resp={tr['response']!r}")

    OUT_JSON.write_text(
        json.dumps({"offline_108": offline_metrics, "live_neon_25": live_metrics, "multiturn_20": conv_report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
