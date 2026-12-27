import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  Mic,
  MicOff,
  Phone,
  PhoneOff,
  RotateCcw,
  Send,
  User,
  Volume2,
  VolumeX,
} from "lucide-react";
import { api } from "../api";
import type { Visit, WorkflowTurnResponse } from "../types";

interface MessageItem {
  role: "customer" | "agent";
  text: string;
  meta?: string;
}

const SCENARIO_CHIPS = [
  { label: "TC3: Won't be home", input: "Actually I will not be home tomorrow", type: "free_text" as const },
  { label: "TC4: After lunch, maybe", input: "Come sometime after lunch, maybe.", type: "free_text" as const },
  { label: "TC6: Burning smell", input: "There is a burning smell coming from my washing machine.", type: "free_text" as const },
  { label: "TC7: Unknown price", input: "How much does commercial wine cooler compressor replacement cost?", type: "faq" as const },
  { label: "TC8: Do not call", input: "Do not call me again.", type: "free_text" as const },
  { label: "Hinglish complete", input: "Mere AC cooling nahi kar raha hai. Landmark City Park ke paas hai. Kal 2 se 4 baje aa sakte ho?", type: "free_text" as const },
];

type SpeechRecognitionLike = {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

export function CallSimulator({ onDataChanged }: { onDataChanged: () => void }) {
  const [visits, setVisits] = useState<Visit[]>([]);
  const [selectedVisitId, setSelectedVisitId] = useState<number | null>(null);
  const [threadId, setThreadId] = useState<string>(`demo-${Date.now()}`);
  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [input, setInput] = useState("");
  const [language, setLanguage] = useState<"english" | "hindi" | "hinglish">("hinglish");
  const [lastResponse, setLastResponse] = useState<WorkflowTurnResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [listening, setListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  const selectedVisit = visits.find((v) => v.id === selectedVisitId) || null;
  const speechSupported =
    typeof window !== "undefined" &&
    ("SpeechRecognition" in window || "webkitSpeechRecognition" in window);

  const loadVisits = async () => {
    try {
      const data = await api.visits(50);
      setVisits(data.items);
      if (data.items.length > 0 && selectedVisitId === null) {
        setSelectedVisitId(data.items[0].id);
        const lang = data.items[0].customer?.preferred_language;
        if (lang) setLanguage(lang);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  };

  useEffect(() => {
    loadVisits();
  }, []);

  const speak = (text: string) => {
    if (!ttsEnabled || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = language === "hindi" ? "hi-IN" : "en-IN";
    window.speechSynthesis.speak(utter);
  };

  const resetThread = (visit?: Visit) => {
    const id = visit?.id ?? selectedVisitId ?? "x";
    setThreadId(`visit-${id}-${Date.now()}`);
    setMessages([]);
    setLastResponse(null);
    setError(null);
  };

  const sendTurn = async (
    inputType: "dtmf" | "no_answer" | "changed_mind" | "free_text" | "faq",
    customerInput?: string,
    label?: string
  ) => {
    if (!selectedVisit) return;
    setLoading(true);
    setError(null);
    const displayText =
      label ||
      (inputType === "dtmf"
        ? `Pressed key: ${customerInput}`
        : inputType === "no_answer"
          ? "(Customer did not answer)"
          : customerInput || "");

    setMessages((prev) => [...prev, { role: "customer", text: displayText }]);

    try {
      const res = await api.workflowTurn({
        customer_id: selectedVisit.customer_id,
        visit_id: selectedVisit.id,
        thread_id: threadId,
        customer_input: customerInput,
        input_type: inputType,
        language,
      });
      setLastResponse(res);
      setMessages((prev) => [
        ...prev,
        {
          role: "agent",
          text: res.agent_message,
          meta: `${res.current_step} · ${res.status}`,
        },
      ]);
      speak(res.agent_message);
      await loadVisits();
      onDataChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const toggleMic = () => {
    if (!speechSupported) return;
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const Ctor = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!Ctor) return;
    const rec = new Ctor();
    rec.lang = language === "hindi" ? "hi-IN" : "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (e) => {
      const transcript = e.results?.[0]?.[0]?.transcript || "";
      if (transcript) setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Left: Controls & Conversation */}
      <div className="space-y-4 lg:col-span-7">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 flex-1">
              <label className="mb-1 block text-xs font-medium text-slate-400">
                Select Scheduled Visit
              </label>
              <select
                value={selectedVisitId ?? ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  setSelectedVisitId(id);
                  const v = visits.find((item) => item.id === id);
                  if (v?.customer?.preferred_language) setLanguage(v.customer.preferred_language);
                  resetThread(v);
                }}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
              >
                {visits.map((v) => (
                  <option key={v.id} value={v.id}>
                    #{v.id} · {v.customer?.name} — {v.appliance_type} ({v.time_slot}) [{v.status}]
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-400">Language</label>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value as "english" | "hindi" | "hinglish")}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              >
                <option value="english">English</option>
                <option value="hinglish">Hinglish</option>
                <option value="hindi">Hindi</option>
              </select>
            </div>
            <div className="flex items-end gap-2 pt-5">
              <button
                onClick={() => setTtsEnabled((v) => !v)}
                title="Toggle spoken replies"
                className={`rounded-lg border px-3 py-2 text-sm ${
                  ttsEnabled
                    ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
                    : "border-slate-700 bg-slate-950 text-slate-400"
                }`}
              >
                {ttsEnabled ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}
              </button>
              <button
                onClick={() => resetThread()}
                title="New conversation thread"
                className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800"
              >
                <RotateCcw className="h-4 w-4" /> Reset
              </button>
            </div>
          </div>

          {/* IVR Keypad */}
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              disabled={loading || !selectedVisit}
              onClick={() => sendTurn("dtmf", "1", "Pressed 1 (Confirm)")}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Phone className="h-3.5 w-3.5" /> 1: Confirm
            </button>
            <button
              disabled={loading || !selectedVisit}
              onClick={() => sendTurn("dtmf", "2", "Pressed 2 (Cancel)")}
              className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
            >
              2: Cancel
            </button>
            <button
              disabled={loading || !selectedVisit}
              onClick={() => sendTurn("dtmf", "3", "Pressed 3 (Reschedule)")}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
            >
              3: Reschedule
            </button>
            <button
              disabled={loading || !selectedVisit}
              onClick={() => sendTurn("dtmf", "7", "Pressed 7 (Invalid Key)")}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              7: Invalid Key
            </button>
            <button
              disabled={loading || !selectedVisit}
              onClick={() => sendTurn("no_answer", undefined, "No Answer")}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              <PhoneOff className="h-3.5 w-3.5" /> No Answer
            </button>
          </div>

          {/* Quick Mandatory Scenario Chips */}
          <div className="mt-3 flex flex-wrap gap-1.5">
            {SCENARIO_CHIPS.map((chip) => (
              <button
                key={chip.label}
                disabled={loading || !selectedVisit}
                onClick={() => sendTurn(chip.type, chip.input, chip.input)}
                className="rounded-full border border-slate-700/80 bg-slate-950 px-2.5 py-1 text-xs text-slate-300 hover:border-sky-500/60 hover:text-sky-300 disabled:opacity-50"
              >
                {chip.label}
              </button>
            ))}
          </div>
        </div>

        {/* Conversation Thread */}
        <div className="flex h-[340px] flex-col rounded-xl border border-slate-800 bg-slate-900/70">
          <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5 text-xs text-slate-400">
            <span>Live Conversation Transcript</span>
            <span className="font-mono text-[11px] text-slate-500">thread: {threadId}</span>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto p-4">
            {messages.length === 0 && (
              <p className="text-center text-sm text-slate-500 pt-12">
                Press a keypad option or send a Hindi / English / Hinglish message to begin.
              </p>
            )}
            {messages.map((m, idx) => (
              <div
                key={idx}
                className={`flex gap-2.5 ${m.role === "customer" ? "justify-end" : "justify-start"}`}
              >
                {m.role === "agent" && (
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-emerald-500/20 text-emerald-300">
                    <Bot className="h-4 w-4" />
                  </div>
                )}
                <div
                  className={`max-w-[80%] rounded-xl px-3.5 py-2 text-sm ${
                    m.role === "customer"
                      ? "bg-sky-600/90 text-white"
                      : "border border-slate-700/70 bg-slate-950 text-slate-100"
                  }`}
                >
                  <p>{m.text}</p>
                  {m.meta && <p className="mt-1 text-[11px] text-slate-400">{m.meta}</p>}
                </div>
                {m.role === "customer" && (
                  <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-sky-500/20 text-sky-300">
                    <User className="h-4 w-4" />
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Input Bar */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!input.trim()) return;
              const text = input.trim();
              setInput("");
              sendTurn("free_text", text, text);
            }}
            className="flex items-center gap-2 border-t border-slate-800 p-3"
          >
            {speechSupported && (
              <button
                type="button"
                onClick={toggleMic}
                title="Voice input (Web Speech API)"
                className={`rounded-lg border p-2 ${
                  listening
                    ? "border-rose-500 bg-rose-500/20 text-rose-300"
                    : "border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800"
                }`}
              >
                {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              </button>
            )}
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Type or speak in English, Hindi, or Hinglish..."
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading || !input.trim() || !selectedVisit}
              className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Send className="h-4 w-4" /> {loading ? "..." : "Send"}
            </button>
          </form>
        </div>
        {error && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}
      </div>

      {/* Right: Live Inspector */}
      <div className="space-y-4 lg:col-span-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="text-sm font-semibold text-slate-200">LangGraph Execution State</h3>
          {!lastResponse ? (
            <p className="mt-3 text-xs text-slate-500">
              No turn executed yet. Trigger a call turn to inspect live agent output.
            </p>
          ) : (
            <div className="mt-3 space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-lg bg-slate-950 p-2.5">
                  <span className="text-slate-500">Current Step</span>
                  <p className="mt-0.5 font-semibold text-emerald-300">{lastResponse.current_step}</p>
                </div>
                <div className="rounded-lg bg-slate-950 p-2.5">
                  <span className="text-slate-500">Status</span>
                  <p className="mt-0.5 font-semibold text-sky-300">{lastResponse.status}</p>
                </div>
                <div className="rounded-lg bg-slate-950 p-2.5">
                  <span className="text-slate-500">Next Action</span>
                  <p className="mt-0.5 font-medium text-slate-200">
                    {lastResponse.next_action_required}
                  </p>
                </div>
                <div className="rounded-lg bg-slate-950 p-2.5">
                  <span className="text-slate-500">Scheduled?</span>
                  <p className="mt-0.5 font-medium text-slate-200">
                    {lastResponse.scheduling_completed ? "Yes" : "No"}
                  </p>
                </div>
              </div>

              {lastResponse.escalation_required && (
                <div className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-amber-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <div>
                    <p className="font-semibold">Human Escalation Triggered</p>
                    <p className="mt-0.5 text-amber-200/80">{lastResponse.escalation_reason}</p>
                  </div>
                </div>
              )}

              {lastResponse.alternatives.length > 0 && (
                <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3">
                  <p className="font-semibold text-sky-200">Suggested Alternative Slots</p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {lastResponse.alternatives.map((a, i) => (
                      <span
                        key={i}
                        className="rounded bg-slate-950 px-2 py-1 text-[11px] text-sky-300"
                      >
                        {a.time_slot} ({a.technician_name})
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="text-sm font-semibold text-slate-200">Extracted Structured JSON</h3>
          <pre className="mt-2 max-h-[200px] overflow-auto rounded-lg bg-slate-950 p-3 text-xs text-emerald-300">
            {lastResponse?.extracted_details
              ? JSON.stringify(lastResponse.extracted_details, null, 2)
              : "// Appears after Detail Agent extraction"}
          </pre>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="text-sm font-semibold text-slate-200">Decision / RAG Payload</h3>
          <pre className="mt-2 max-h-[200px] overflow-auto rounded-lg bg-slate-950 p-3 text-xs text-sky-300">
            {lastResponse?.scheduling_result
              ? JSON.stringify(lastResponse.scheduling_result, null, 2)
              : lastResponse?.rag_result
                ? JSON.stringify(lastResponse.rag_result, null, 2)
                : "// Appears after Decision Agent or RAG step"}
          </pre>
        </div>
      </div>
    </div>
  );
}
