# 3-Minute Demo Video Script & Recording Checklist

> **Status: Script ready — video has NOT been recorded yet.**

---

## Recording Checklist (Before Pressing Record)
- [ ] Confirm `SARVAM_TTS_MODEL=bulbul:v3` and `SARVAM_TTS_VOICE=priya` are set on Render so voice playback works cleanly.
- [ ] Confirm the latest `rebuild-v2` address-extraction fix (`9ee11af`) is promoted/deployed before recording the Azamgarh / Hindi address flow.
- [ ] Open `https://voice-ai-agent-blond.vercel.app/` (or `http://127.0.0.1:5173/`) in a clean browser window at `1280×720` or `1920×1080`.
- [ ] Test microphone permission and speaker volume once beforehand.
- [ ] Open a second tab on LangSmith (`shramii-voice-ai-agent` project) showing the live traces.
- [ ] Ensure **no** `.env` files, API keys, or real personal phone numbers are visible on screen.

---

## 3-Minute Script

| Time | Screen | Narration / Action |
|---|---|---|
| **0:00 – 0:25** | Landing page (`/`) | Introduce **Shramii Voice AI** — a bilingual (English, Hindi, Hinglish) home appliance repair booking assistant powered by FastAPI, LangGraph V2, Sarvam AI STT/TTS, Gemini + Neon `pgvector` RAG, MongoDB Atlas, and LangSmith. Scroll briefly through the bilingual demo preview and workflow cards. |
| **0:25 – 0:55** | Click **Try Live Demo** → `/demo` | Point out the green **Connected** badge and clean UI (no debug/internal IDs). Select an `AC • Scheduled` booking and explain that voice and text share the exact same stateful session. |
| **0:55 – 1:35** | `/demo` Voice + Hinglish Booking | Click the **Mic** button, say `"Haan confirm hai"`, show the `You (Voice)` transcript + spoken reply. Then type or speak `"AC se thandi hawa nahi aa rahi, Indiranagar metro ke paas, parso 14:00-16:00"` and highlight **Booking Update → Confirmed & Scheduled** with technician and slot assigned. |
| **1:35 – 2:00** | `/demo` FAQ & Unknown Pricing | Click **New Conversation**. Ask `"AC service ka charge kitna hai?"` (returns grounded `₹599`). Then ask `"OLED TV panel repair ka price kya hai?"` (refuses to invent a price and escalates to human coordinator). |
| **2:00 – 2:25** | `/demo` Safety & DNC | Click **New Conversation**. Send `"Mere AC se jalne ki smell aa rahi hai"` → show immediate **Safety Alert / Escalated to Team**. Click **New Conversation**, send `"Dobara call mat karo, what is AC price?"` → show **Do not call** overrides everything. |
| **2:25 – 2:50** | LangSmith Tab | Switch to LangSmith (`shramii-voice-ai-agent`). Show the successful `calling → detail → decision` trace and the escalated `human_handoff` trace with exact spans and latencies. |
| **2:50 – 3:00** | Back to `/demo` or Slide | Wrap up: `334` passing automated tests, clean React production build, polyglot Neon PostgreSQL + MongoDB persistence, and clear roadmap for Exotel telephony once KYC/Caller ID is active. |
