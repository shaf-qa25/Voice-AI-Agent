export interface DemoScenario {
  id: string;
  label: string;
  language: string;
  appliance: string;
  accent: string;
  accentText: string;
  outcomeBadge: string;
  messages: Array<{
    role: "agent" | "customer";
    text: string;
    meta: string;
  }>;
}

export const DEMO_SCENARIOS: DemoScenario[] = [
  {
    id: "ac-confirm",
    label: "AC Confirmation",
    language: "Hinglish",
    appliance: "Split AC • Indiranagar",
    accent: "bg-[#3158F5]",
    accentText: "text-white",
    outcomeBadge: "SCHEDULED • 14:00-16:00",
    messages: [
      {
        role: "agent",
        text: "Namaste! Main Shramii Voice AI se bol rahi hoon. Kal aapki Split AC service ke liye confirm karne ke liye press 1 dabayein, ya seedhe bataiye.",
        meta: "Calling Agent • Turn 1",
      },
      {
        role: "customer",
        text: "Haan confirm hai, lekin cooling bilkul nahi ho rahi. Main 100 Feet Road Indiranagar metro ke paas rehta hoon. 2 baje ke baad aaiye.",
        meta: "Customer • Hinglish",
      },
      {
        role: "agent",
        text: "Samajh gayi! Issue note kar liya: AC not cooling, landmark Indiranagar metro. Slot 14:00-16:00 confirm ho gaya — technician Rajesh Sharma assigned.",
        meta: "Detail → Decision • Scheduled",
      },
    ],
  },
  {
    id: "safety-escalation",
    label: "Safety Hazard",
    language: "Hindi + English",
    appliance: "Geyser • Malviya Nagar",
    accent: "bg-[#FF6B2C]",
    accentText: "text-white",
    outcomeBadge: "URGENT ESCALATION",
    messages: [
      {
        role: "agent",
        text: "Namaste! Aapki Geyser repair visit ke baare mein confirmation chahiye. Kya aap aaj 11:00-13:00 slot confirm kar rahe hain?",
        meta: "Calling Agent • Turn 1",
      },
      {
        role: "customer",
        text: "Switch on karte hi sparks aa rahe hain aur jalne ki smell aa rahi hai!",
        meta: "Customer • Urgent",
      },
      {
        role: "agent",
        text: "Turant power switch band kar dijiye. Safety issue detect hua hai — maine aapki request turant human coordinator ko escalate kar di hai.",
        meta: "Detail Agent • Safety Override",
      },
    ],
  },
  {
    id: "reschedule",
    label: "Reschedule",
    language: "English",
    appliance: "Washing Machine • Bandra",
    accent: "bg-[#8337ED]",
    accentText: "text-white",
    outcomeBadge: "WAITLIST / ALT SLOTS",
    messages: [
      {
        role: "agent",
        text: "Hello! Calling from Shramii regarding your Washing Machine repair. Press 1 to confirm, 2 to cancel, or 3 to reschedule.",
        meta: "Calling Agent • Turn 1",
      },
      {
        role: "customer",
        text: "Pressed 3 — I am travelling tomorrow morning. Can we shift to 16:00-18:00 near Pali Hill?",
        meta: "Customer • DTMF 3 + Text",
      },
      {
        role: "agent",
        text: "Got it! Checking active technicians skilled in Washing Machines for 16:00-18:00. If full, you will get immediate alternative slots or waitlist priority.",
        meta: "Decision Agent • Slot Check",
      },
    ],
  },
];

export const HOW_IT_WORKS_STEPS = [
  {
    step: "01",
    title: "Calling Agent",
    subtitle: "B1 • Intent & DTMF",
    description:
      "Detects confirm, cancel, reschedule, FAQ, no-answer, invalid keypad input, or Do-Not-Call requests with bounded retries.",
    color: "bg-[#3158F5] text-white",
    pill: "DTMF 1 / 2 / 3",
  },
  {
    step: "02",
    title: "Detail Agent",
    subtitle: "B2 • Bilingual Capture",
    description:
      "Extracts appliance type, exact problem, nearby landmark, and unambiguous time slot across English, Hindi, and Hinglish.",
    color: "bg-[#8337ED] text-white",
    pill: "Safety First",
  },
  {
    step: "03",
    title: "Decision Agent",
    subtitle: "B3 • Deterministic Rules",
    description:
      "Matches skill-compatible technicians, blocks double bookings, checks waitlist candidates, and assigns the best open slot.",
    color: "bg-[#C8FF18] text-[#111111]",
    pill: "Zero Hallucinations",
  },
  {
    step: "04",
    title: "Safe Escalation",
    subtitle: "Human-in-the-Loop",
    description:
      "Gas leaks, sparks, burning smells, or repeated ambiguity route straight to a human coordinator with full context.",
    color: "bg-[#FF6B2C] text-white",
    pill: "Instant Handoff",
  },
];

export const FEATURE_CARDS = [
  {
    title: "Speaks natural Hinglish",
    body: "Customers mix Hindi and English effortlessly—'AC thanda nahi kar raha, kal 2 baje aana'. Shramii parses it cleanly.",
    tag: "Bilingual AI",
    bg: "bg-[#3158F5]",
    text: "text-white",
    muted: "text-white/80",
    span: "md:col-span-2",
  },
  {
    title: "DTMF + free text",
    body: "Works with classic keypad presses (1, 2, 3) and rich natural-language replies inside one unified workflow.",
    tag: "IVR Ready",
    bg: "bg-[#C8FF18]",
    text: "text-[#111111]",
    muted: "text-[#111111]/75",
    span: "md:col-span-1",
  },
  {
    title: "Zero double-bookings",
    body: "Scheduling is deterministic—no LLM guessing which technician is free or qualified for an appliance.",
    tag: "Rule Engine",
    bg: "bg-[#06B6D4]",
    text: "text-[#111111]",
    muted: "text-[#111111]/75",
    span: "md:col-span-1",
  },
  {
    title: "Safety hazard radar",
    body: "Burning smells, smoke, sparks, electric shock, or gas leaks immediately override normal booking and escalate.",
    tag: "Priority Shield",
    bg: "bg-[#FF6B2C]",
    text: "text-white",
    muted: "text-white/85",
    span: "md:col-span-1",
  },
  {
    title: "Stateful LangGraph memory",
    body: "Every turn persists via PostgreSQL checkpointing so multi-turn calls resume cleanly across retries.",
    tag: "V2 Pipeline",
    bg: "bg-[#8337ED]",
    text: "text-white",
    muted: "text-white/80",
    span: "md:col-span-1",
  },
];

export const STATUS_EXAMPLES = [
  {
    badge: "SCHEDULE",
    badgeClass: "bg-[#C8FF18] text-[#111111]",
    appliance: "Split AC Repair",
    slot: "14:00-16:00",
    tech: "Skill-matched technician assigned",
    summary: "All details verified, no overlap detected, booking confirmed for the requested window.",
  },
  {
    badge: "WAITLIST",
    badgeClass: "bg-[#06B6D4] text-[#111111]",
    appliance: "Washing Machine",
    slot: "11:00-13:00 (Full)",
    tech: "Queued with priority rank",
    summary: "Preferred slot is full; customer receives alternative open slots and automatic backfill eligibility.",
  },
  {
    badge: "URGENT_ESCALATION",
    badgeClass: "bg-[#FF6B2C] text-white",
    appliance: "Geyser / Water Heater",
    slot: "Immediate Review",
    tech: "Routed to Human Coordinator",
    summary: "Hazard keywords detected (sparks / burning smell). Automated booking halted for customer safety.",
  },
  {
    badge: "STOPPED_DNC",
    badgeClass: "bg-[#111111] text-white",
    appliance: "Refrigerator",
    slot: "No Further Contact",
    tech: "Contact Halted",
    summary: "Customer requested Do-Not-Call. Workflow stops immediately and records DNC preference.",
  },
];

export const FAQ_ITEMS = [
  {
    question: "How does the live Voice Agent Tester connect to the backend?",
    answer:
      "Every message, DTMF keypad press, or no-answer action sends a real POST request to /api/v2/workflow/turn with your persistent session_id and selected visit_id. There are zero mocked responses or hardcoded booking decisions.",
  },
  {
    question: "Does it support Hindi, Hinglish, and English?",
    answer:
      "Yes. Customers can write naturally in English, Hindi, or Hinglish—for example describing an appliance fault, landmark, and preferred slot in a single mixed sentence.",
  },
  {
    question: "How is session_id persisted across turns?",
    answer:
      "Your active session_id is stored in localStorage so multi-turn conversations stay tied to the same backend LangGraph thread. Clicking New Conversation generates a fresh session_id and clears local transcript state.",
  },
  {
    question: "Are real phone calls placed from this interface?",
    answer:
      "No. This B4 Step 4 interface tests the complete B1 → B2 → B3 LangGraph backend over HTTP using text and DTMF controls. Telephony integration (Sarvam/Exotel) comes in a later step.",
  },
  {
    question: "What happens if a customer reports sparks, smoke, or gas leak?",
    answer:
      "The Detail Agent triggers a safety override, marks urgency_flag and requires_human_review as true, stops automated slot assignment, and routes the visit straight to human_escalation.",
  },
];
