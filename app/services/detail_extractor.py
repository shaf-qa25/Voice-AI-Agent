"""Deterministic, rule-based detail extraction and safety detection (no LLM)."""

from datetime import date, timedelta
import re

from app.schemas.detail import (
    DetailField,
    FieldConfidenceSource,
    FieldObservation,
    VALID_TIME_SLOTS,
)

# ---------------------------------------------------------------------------
# 1. Safety Hazard Detection (ALWAYS runs before normal extraction)
# ---------------------------------------------------------------------------

_SAFETY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Burning smell reported",
        re.compile(r"burning smell|burnt smell|smell of burning|burning odor|jalne ki|jal raha|jal rahi|जलने की|जल रहा|जल रही", re.IGNORECASE),
    ),
    (
        "Smoke reported",
        re.compile(r"\bsmoke\b|\bsmoking\b|\bdhuan\b|\bdhua\b|धुआं|धुआँ|धुएं", re.IGNORECASE),
    ),
    (
        "Sparks or short circuit reported",
        re.compile(r"\bspark\b|\bsparking\b|\bsparks\b|short circuit|\bchingari\b|चिंगारी|शॉर्ट सर्किट", re.IGNORECASE),
    ),
    (
        "Electric shock hazard reported",
        re.compile(r"electric shock|\bshocking\b|electrocut|current lag|\bjhatka\b|करंट|झटका", re.IGNORECASE),
    ),
    (
        "Gas leakage reported",
        re.compile(r"gas leak|gas leakage|leaking gas|gas smell|गैस लीक|गैस की बदबू", re.IGNORECASE),
    ),
    (
        "Fire or flame reported",
        re.compile(r"\bfire\b|\bflame\b|\baag\b|आग", re.IGNORECASE),
    ),
)


def detect_safety_hazard(message: str) -> str | None:
    """Return a clear escalation reason if any urgent safety symptom is detected."""
    text = (message or "").strip()
    if not text:
        return None
    for reason, pattern in _SAFETY_RULES:
        if pattern.search(text):
            return f"Urgent safety hazard: {reason}."
    return None


# ---------------------------------------------------------------------------
# 2. Appliance Aliases (English, Hinglish, Hindi Devanagari)
# ---------------------------------------------------------------------------

_APPLIANCE_ASCII_ALIASES: dict[str, tuple[str, ...]] = {
    "Washing Machine": ("washing machine", "washer", "spin dryer"),
    "RO Water Purifier": ("ro water purifier", "water purifier", "purifier", "ro filter", "ro"),
    "Refrigerator": ("refrigerator", "fridge", "freezer"),
    "Microwave": ("microwave", "oven"),
    "Geyser": ("geyser", "water heater"),
    "Dishwasher": ("dishwasher", "dish washer"),
    "AC": ("split ac", "window ac", "air conditioner", "a.c", "ac"),
}

_APPLIANCE_HINDI_ALIASES: dict[str, tuple[str, ...]] = {
    "Washing Machine": ("वॉशिंग मशीन", "वाशिंग मशीन"),
    "RO Water Purifier": ("वॉटर प्यूरीफायर", "प्यूरीफायर", "आरओ", "आरो"),
    "Refrigerator": ("रेफ्रिजरेटर", "फ्रिज"),
    "Microwave": ("माइक्रोवेव",),
    "Geyser": ("गीज़र", "गीजर"),
    "Dishwasher": ("डिशवॉशर",),
    "AC": ("एसी",),
}


def extract_appliance_type(message: str) -> str | None:
    """Normalize explicit appliance mention into a canonical appliance name."""
    text = (message or "").strip()
    if not text:
        return None

    for canonical, aliases in _APPLIANCE_HINDI_ALIASES.items():
        if any(alias in text for alias in aliases):
            return canonical

    for canonical, aliases in _APPLIANCE_ASCII_ALIASES.items():
        for alias in aliases:
            pattern = re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
            if pattern.search(text):
                return canonical

    return None


# ---------------------------------------------------------------------------
# 3. Appliance Problem / Symptoms
# ---------------------------------------------------------------------------

_PROBLEM_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Not cooling",
        re.compile(
            r"not cooling|no cooling|cooling nahi|thanda nahi|cool nahi|thandi hawa nahi|ठंडा नहीं|कूलिंग नहीं|ठंडी हवा नहीं",
            re.IGNORECASE,
        ),
    ),
    (
        "Water leaking",
        re.compile(
            r"water leak|leaking water|pani leak|pani tapak|water dripping|पानी लीक|पानी टपक",
            re.IGNORECASE,
        ),
    ),
    (
        "Not turning on",
        re.compile(
            r"not turning on|won't turn on|wont turn on|not starting|dead|chalu nahi|start nahi|चालू नहीं|स्टार्ट नहीं",
            re.IGNORECASE,
        ),
    ),
    (
        "Not heating",
        re.compile(r"not heating|garam nahi|heating nahi|गर्म नहीं", re.IGNORECASE),
    ),
    (
        "Not spinning",
        re.compile(r"not spinning|spin nahi|ghoom nahi|घूम नहीं", re.IGNORECASE),
    ),
    (
        "Not draining",
        re.compile(r"not draining|drain nahi|pani nahi nikal|पानी नहीं निकल", re.IGNORECASE),
    ),
    (
        "Loud noise or vibration",
        re.compile(r"loud noise|strange noise|noise|vibrat|awaz aa|awaaz aa|शोर|आवाज़|आवाज", re.IGNORECASE),
    ),
    (
        "Bad taste or odor",
        re.compile(r"bad taste|weird taste|smell|badbu|बदबू|स्वाद खराब", re.IGNORECASE),
    ),
    (
        "Door not closing properly",
        re.compile(r"door not closing|door broken|darwaza band nahi|दरवाजा बंद नहीं", re.IGNORECASE),
    ),
    (
        "Error code on display",
        re.compile(r"error code|display error|blinking|एरर कोड", re.IGNORECASE),
    ),
)

_VAGUE_PROBLEM_RE = re.compile(
    r"kuch problem hai|some problem|something is wrong|not working properly|"
    r"kaam nahi kar raha|kharab hai|kharab ho gaya|kharab ho gayi|"
    r"कुछ समस्या है|खराब है|खराब हो गया|खराब हो गई|काम नहीं कर रहा",
    re.IGNORECASE,
)


def extract_appliance_problem(message: str) -> tuple[str | None, str | None]:
    """Return ``(confirmed_problem, ambiguous_excerpt)`` without inventing symptoms."""
    text = (message or "").strip()
    if not text:
        return None, None

    matched: list[str] = []
    for label, pattern in _PROBLEM_RULES:
        if pattern.search(text):
            matched.append(label)

    if matched:
        return "; ".join(matched), None

    vague = _VAGUE_PROBLEM_RE.search(text)
    if vague:
        return None, vague.group(0)

    return None, None


# ---------------------------------------------------------------------------
# 4. Address Area & Landmark + Refusal Detection
# ---------------------------------------------------------------------------

_LANDMARK_REFUSAL_RE = re.compile(
    r"don't want to share (?:a |the )?landmark|dont want to share (?:a |the )?landmark|"
    r"cannot share (?:a |the )?landmark|can't share (?:a |the )?landmark|"
    r"no landmark|skip landmark|landmark nahi dena|landmark nahi batana|landmark nahi hai|"
    r"लैंडमार्क नहीं देना|लैंडमार्क नहीं बताना|लैंडमार्क नहीं है",
    re.IGNORECASE,
)

_AREA_REFUSAL_RE = re.compile(
    r"don't want to share (?:my |the )?(?:address|area)|dont want to share (?:my |the )?(?:address|area)|"
    r"no address|address nahi dena|address nahi batana|area nahi batana|"
    r"पता नहीं देना|एरिया नहीं बताना",
    re.IGNORECASE,
)

_GENERIC_REFUSAL_RE = re.compile(
    r"don't want to share|dont want to share|prefer not to say|nahi batana|nahi dena|नहीं बताना|नहीं देना",
    re.IGNORECASE,
)

_AREA_EXPLICIT_RE = re.compile(
    r"\b(?:area|address|location)\s*(?:is|:|-)\s*([A-Za-z0-9\s,.\-]+?)(?=[,.;]|\b(?:near|opposite|behind|next to|landmark)\b|$)",
    re.IGNORECASE,
)
_AREA_LIVE_IN_HINDI_RE = re.compile(
    r"(?:मैं|हम)\s+([\u0900-\u097F0-9A-Za-z\s,\-]+?)\s+में\s+(?:रहता|रहती|रहते)\s*(?:हूँ|हूं|है|हैं)?",
    re.IGNORECASE,
)
_AREA_LIVE_IN_HINGLISH_RE = re.compile(
    r"\b(?:main|mai|hum)\s+([A-Za-z0-9\s,\-]+?)\s+(?:mein|me)\s+(?:rehta|rehti|rehte)\b",
    re.IGNORECASE,
)
_AREA_LIVE_IN_ENGLISH_RE = re.compile(
    r"\bi\s+(?:live|stay)\s+in\s+([A-Za-z0-9\s,\-]+?)(?=[,.;]|\b(?:near|opposite|behind|next to|landmark)\b|$)",
    re.IGNORECASE,
)
_FREEFORM_ADDRESS_RE = re.compile(
    r"(?:\b(?:block|ablock|flat|house|h\.?\s*no|plot|gali|lane|street|road|colony|nagar|puram|pura|patti|vihar|enclave|mohalla|sector|phase|ward|chawk|chowk|bazar|bazaar|marg)\b"
    r"|^\s*[A-Za-z]\s*[-]?\s*\d{1,4}\b"
    r"|^\s*\d{1,4}\s*[/\-]\s*[A-Za-z0-9]+\b)",
    re.IGNORECASE,
)
_NON_ADDRESS_QUESTION_OR_COMPLAINT_RE = re.compile(
    r"\?|कितनी बार|बता तो दिया|पहले ही बता|already told|already said|kitni baar|bata to diya|"
    r"bata diya|nahi pata|samajh nahi|dobara|repeat|hello|hi|namaste|हेलो|नमस्ते|"
    r"price|charge|kitna|warranty|cancel|reschedule|कैंसल|कैंसिल|रीशेड्यूल|रद्द|"
    r"after lunch|morning|afternoon|evening|subah|shaam|dopahar|maybe|shayad|kal|parso|aaj|"
    r"today|tomorrow|yesterday|yes|no|ok|okay|haan|haa|nahi|theek|thik",
    re.IGNORECASE,
)
_AREA_SECTOR_RE = re.compile(r"\b(sector\s*\d+[A-Za-z]?)\b", re.IGNORECASE)
_KNOWN_AREA_TERMS: tuple[str, ...] = (
    "Indiranagar",
    "Koramangala",
    "Whitefield",
    "Jayanagar",
    "HSR Layout",
    "BTM Layout",
    "Marathahalli",
    "Gomti Nagar",
    "Andheri",
    "Bandra",
    "Powai",
    "Saket",
    "Rohini",
    "Dwarka",
    "Noida",
    "Gurgaon",
    "Gurugram",
)
_HINDI_AREA_TERMS: tuple[str, ...] = (
    "गोमती नगर",
    "इंदिरानगर",
    "कोरमंगला",
    "साकेत",
    "रोहिणी",
    "द्वारका",
    "नोएडा",
    "गुड़गांव",
    "बांद्रा",
    "अंधेरी",
)

_LANDMARK_ASCII_RE = re.compile(
    r"(?:\blandmark\s*(?:is|:|-)\s*|\bnear\s+|\bopposite\s+|\bbehind\s+|\bnext to\s+)"
    r"([A-Za-z0-9\s]+?)(?=[,.;]|\b(?:today|tomorrow|kal|parso|aaj|at|from|between|morning|evening|afternoon|slot|time)\b|$)",
    re.IGNORECASE,
)
_LANDMARK_HINGLISH_RE = re.compile(
    r"([A-Za-z0-9\s]+?)\s+(?:ke paas|ke pass|ke samne|ke peeche)\b",
    re.IGNORECASE,
)
_LANDMARK_HINDI_RE = re.compile(r"([\u0900-\u097F0-9\s]+?)\s+(?:के पास|के सामने|के पीछे)")


def detect_refused_fields(
    message: str,
    *,
    last_asked_field: DetailField | None = None,
) -> list[DetailField]:
    """Detect fields the customer explicitly refuses to provide."""
    text = (message or "").strip()
    if not text:
        return []

    refused: list[DetailField] = []
    if _LANDMARK_REFUSAL_RE.search(text):
        refused.append(DetailField.ADDRESS_LANDMARK)
    if _AREA_REFUSAL_RE.search(text):
        refused.append(DetailField.ADDRESS_AREA)
    if not refused and last_asked_field is not None and _GENERIC_REFUSAL_RE.search(text):
        if last_asked_field in (DetailField.ADDRESS_LANDMARK, DetailField.ADDRESS_AREA):
            refused.append(last_asked_field)
    return refused


def _clean_place_text(value: str) -> str:
    return value.strip(" \t\r\n.,;।!:-")


def extract_address_area(
    message: str,
    *,
    last_asked_field: DetailField | None = None,
) -> str | None:
    """Extract explicit city, locality, or free-form address without hardcoding a few metros."""
    text = (message or "").strip()
    if not text or _AREA_REFUSAL_RE.search(text):
        return None

    # 1. Explicit "I live in <place>" patterns (Hindi, Hinglish, English)
    for pattern in (_AREA_LIVE_IN_HINDI_RE, _AREA_LIVE_IN_HINGLISH_RE, _AREA_LIVE_IN_ENGLISH_RE):
        match = pattern.search(text)
        if match:
            cleaned = _clean_place_text(match.group(1))
            if cleaned and len(cleaned) >= 2:
                return cleaned

    # 2. Known Hindi metro terms (fast path)
    for term in _HINDI_AREA_TERMS:
        if term in text:
            return term

    # 3. Explicit "area/address/location is ..."
    explicit = _AREA_EXPLICIT_RE.search(text)
    if explicit:
        cleaned = _clean_place_text(explicit.group(1))
        if cleaned:
            return cleaned

    # 4. Sector pattern
    sector = _AREA_SECTOR_RE.search(text)
    if sector:
        return sector.group(1).strip().title()

    # 5. Known English metro terms
    for term in _KNOWN_AREA_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE):
            return term

    # 6. Generalized free-form house/block/locality address (e.g. "A 25 Ablock 60 Salimpura")
    cleaned_full = _clean_place_text(text)
    if (
        cleaned_full
        and 3 <= len(cleaned_full) <= 120
        and len(cleaned_full.split()) <= 14
        and not _NON_ADDRESS_QUESTION_OR_COMPLAINT_RE.search(cleaned_full)
        and _FREEFORM_ADDRESS_RE.search(cleaned_full)
    ):
        return cleaned_full

    # 7. Direct contextual reply when the agent specifically asked for area/address
    if (
        last_asked_field == DetailField.ADDRESS_AREA
        and cleaned_full
        and 3 <= len(cleaned_full) <= 80
        and 1 <= len(cleaned_full.split()) <= 8
        and not _NON_ADDRESS_QUESTION_OR_COMPLAINT_RE.search(cleaned_full)
        and not _GENERIC_REFUSAL_RE.search(cleaned_full)
    ):
        return cleaned_full

    return None


def extract_address_landmark(message: str) -> str | None:
    """Extract an explicit nearby landmark phrase without guessing."""
    text = (message or "").strip()
    if not text or _LANDMARK_REFUSAL_RE.search(text):
        return None

    hindi = _LANDMARK_HINDI_RE.search(text)
    if hindi:
        place = hindi.group(1).strip().split(",")[-1].strip()
        if place:
            return f"{place} के पास" if "के पास" in text else hindi.group(0).strip()

    hinglish = _LANDMARK_HINGLISH_RE.search(text)
    if hinglish:
        place = hinglish.group(1).strip().split(",")[-1].strip()
        if place:
            # Trim leading sentence words like "visit in Indiranagar"
            parts = place.split()
            tail = " ".join(parts[-3:]) if len(parts) > 3 else place
            return f"Near {tail.title()}"

    ascii_match = _LANDMARK_ASCII_RE.search(text)
    if ascii_match:
        place = ascii_match.group(1).strip()
        if place:
            lower_full = ascii_match.group(0).lower()
            if lower_full.startswith("opposite"):
                return f"Opposite {place}"
            if lower_full.startswith("behind"):
                return f"Behind {place}"
            if lower_full.startswith("next to"):
                return f"Next to {place}"
            return f"Near {place}" if lower_full.startswith("near") else place

    return None


# ---------------------------------------------------------------------------
# 5. Deterministic Date & Canonical Time-Slot Extraction
# ---------------------------------------------------------------------------

_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_RELATIVE_DATE_RULES: tuple[tuple[int, re.Pattern[str]], ...] = (
    (2, re.compile(r"\bday after tomorrow\b|\bparso\b|परसों", re.IGNORECASE)),
    (1, re.compile(r"\btomorrow\b|\bkal\b|कल", re.IGNORECASE)),
    (0, re.compile(r"\btoday\b|\baaj\b|आज", re.IGNORECASE)),
)
_VAGUE_DATE_RE = re.compile(
    r"\bnext week\b|\bsometime\b|\bany day\b|\blater\b|\bagle hafte\b|\bkabhi bhi\b|अगले हफ्ते|कभी भी",
    re.IGNORECASE,
)


def extract_preferred_date(
    message: str,
    *,
    reference_date: date,
) -> tuple[date | None, str | None]:
    """Deterministically parse explicit or relative dates using ``reference_date``."""
    text = (message or "").strip()
    if not text:
        return None, None

    iso = _ISO_DATE_RE.search(text)
    if iso:
        try:
            return date.fromisoformat(iso.group(1)), None
        except ValueError:
            return None, iso.group(1)

    for offset_days, pattern in _RELATIVE_DATE_RULES:
        if pattern.search(text):
            return reference_date + timedelta(days=offset_days), None

    vague = _VAGUE_DATE_RE.search(text)
    if vague:
        return None, vague.group(0)

    return None, None


_CANONICAL_RANGE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "09:00-11:00",
        re.compile(r"\b0?9(?::00)?\s*(?:-|to|se|से)\s*11(?::00)?\b", re.IGNORECASE),
    ),
    (
        "11:00-13:00",
        re.compile(r"\b11(?::00)?\s*(?:-|to|se|से)\s*(?:13(?::00)?|1(?:\s*pm)?)\b", re.IGNORECASE),
    ),
    (
        "14:00-16:00",
        re.compile(r"\b(?:14(?::00)?|2(?:\s*pm)?)\s*(?:-|to|se|से)\s*(?:16(?::00)?|4(?:\s*pm)?)\b", re.IGNORECASE),
    ),
    (
        "16:00-18:00",
        re.compile(r"\b(?:16(?::00)?|4(?:\s*pm)?)\s*(?:-|to|se|से)\s*(?:18(?::00)?|6(?:\s*pm)?)\b", re.IGNORECASE),
    ),
)

_VAGUE_TIME_RE = re.compile(
    r"after lunch\s*(?:maybe)?|lunch ke baad|dopahar ke baad|sometime|anytime|maybe|"
    r"morning|afternoon|evening|subah|dopahar|shaam|sham|kabhi bhi|not sure|dekhte hain|"
    r"लंच के बाद|दोपहर के बाद|सुबह|दोपहर|शाम|कभी भी",
    re.IGNORECASE,
)


def extract_preferred_time_slot(message: str) -> tuple[str | None, str | None]:
    """Extract only unambiguous canonical slots from ``VALID_TIME_SLOTS``.

    Vague expressions such as ``"after lunch maybe"`` are never converted into
    confirmed slots and are instead returned as the ambiguous excerpt.
    """
    text = (message or "").strip()
    if not text:
        return None, None

    # First check exact canonical slot strings
    for slot in VALID_TIME_SLOTS:
        if slot in text:
            return slot, None

    # Next check explicit unambiguous ranges matching canonical windows
    for slot, pattern in _CANONICAL_RANGE_PATTERNS:
        if pattern.search(text):
            return slot, None

    # Vague time expressions remain ambiguous (never confirmed)
    vague = _VAGUE_TIME_RE.search(text)
    if vague:
        return None, vague.group(0).strip()

    return None, None


# ---------------------------------------------------------------------------
# 6. Unified Turn Extractor
# ---------------------------------------------------------------------------


def extract_detail_observations(
    message: str,
    *,
    turn_number: int,
    reference_date: date,
    last_asked_field: DetailField | None = None,
) -> tuple[list[FieldObservation], list[DetailField], str | None]:
    """Run safety detection first, then extract grounded observations and refusals."""
    text = (message or "").strip()
    if not text:
        return [], [], None

    safety_reason = detect_safety_hazard(text)
    if safety_reason is not None:
        return [], [], safety_reason

    refused = detect_refused_fields(text, last_asked_field=last_asked_field)
    observations: list[FieldObservation] = []

    appliance = extract_appliance_type(text)
    if appliance is not None:
        observations.append(
            FieldObservation(
                field=DetailField.APPLIANCE_TYPE,
                value=appliance,
                source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
                is_ambiguous=False,
                raw_excerpt=text,
                turn_number=turn_number,
            )
        )

    problem, vague_problem = extract_appliance_problem(text)
    if problem is not None:
        observations.append(
            FieldObservation(
                field=DetailField.APPLIANCE_PROBLEM,
                value=problem,
                source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
                is_ambiguous=False,
                raw_excerpt=text,
                turn_number=turn_number,
            )
        )
    elif vague_problem is not None:
        observations.append(
            FieldObservation(
                field=DetailField.APPLIANCE_PROBLEM,
                value=vague_problem,
                source=FieldConfidenceSource.UNCONFIRMED_CANDIDATE,
                is_ambiguous=True,
                raw_excerpt=vague_problem,
                turn_number=turn_number,
            )
        )

    if DetailField.ADDRESS_AREA not in refused:
        area = extract_address_area(text, last_asked_field=last_asked_field)
        if area is not None:
            observations.append(
                FieldObservation(
                    field=DetailField.ADDRESS_AREA,
                    value=area,
                    source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
                    is_ambiguous=False,
                    raw_excerpt=text,
                    turn_number=turn_number,
                )
            )

    if DetailField.ADDRESS_LANDMARK not in refused:
        landmark = extract_address_landmark(text)
        if landmark is not None:
            observations.append(
                FieldObservation(
                    field=DetailField.ADDRESS_LANDMARK,
                    value=landmark,
                    source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
                    is_ambiguous=False,
                    raw_excerpt=text,
                    turn_number=turn_number,
                )
            )

    pref_date, vague_date = extract_preferred_date(text, reference_date=reference_date)
    if pref_date is not None:
        observations.append(
            FieldObservation(
                field=DetailField.PREFERRED_DATE,
                value=pref_date.isoformat(),
                source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
                is_ambiguous=False,
                raw_excerpt=text,
                turn_number=turn_number,
            )
        )
    elif vague_date is not None:
        observations.append(
            FieldObservation(
                field=DetailField.PREFERRED_DATE,
                value=vague_date,
                source=FieldConfidenceSource.UNCONFIRMED_CANDIDATE,
                is_ambiguous=True,
                raw_excerpt=vague_date,
                turn_number=turn_number,
            )
        )

    slot, vague_slot = extract_preferred_time_slot(text)
    if slot is not None:
        observations.append(
            FieldObservation(
                field=DetailField.PREFERRED_TIME_SLOT,
                value=slot,
                source=FieldConfidenceSource.EXPLICIT_CUSTOMER,
                is_ambiguous=False,
                raw_excerpt=text,
                turn_number=turn_number,
            )
        )
    elif vague_slot is not None:
        observations.append(
            FieldObservation(
                field=DetailField.PREFERRED_TIME_SLOT,
                value=vague_slot,
                source=FieldConfidenceSource.UNCONFIRMED_CANDIDATE,
                is_ambiguous=True,
                raw_excerpt=vague_slot,
                turn_number=turn_number,
            )
        )

    return observations, refused, None
