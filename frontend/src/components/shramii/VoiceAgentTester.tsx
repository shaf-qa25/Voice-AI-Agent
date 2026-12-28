import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  Loader2,
  Mic,
  PhoneOff,
  Play,
  RotateCcw,
  Send,
  ShieldAlert,
  User,
  Volume2,
  Wifi,
  WifiOff,
} from "lucide-react";
import { ApiError, createSessionId, workflowApi } from "../../api/workflowApi";
import type {
  ConversationEntry,
  VisitSummary,
  WorkflowV2TurnRequest,
  WorkflowV2TurnResponse,
} from "../../types/workflow";
import { VoiceControls } from "./VoiceControls";

const STORAGE_SESSION_KEY = "shramii_v2_session_id";
const STORAGE_VISIT_KEY = "shramii_v2_visit_id";

const STAGE_LABELS: Record<string, string> = {
  calling: "Confirming Booking",
  detail: "Collecting Details",
  decision: "Checking Slots",
  human_escalation: "Escalated to Team",
  done: "Completed",
};

const STAGE_STYLES: Record<string, string> = {
  calling: "bg-[#3158F5] text-white",
  detail: "bg-[#8337ED] text-white",
  decision: "bg-[#06B6D4] text-[#111111]",
  human_escalation: "bg-[#FF6B2C] text-white",
  done: "bg-[#C8FF18] text-[#111111]",
};

const STATUS_LABELS: Record<string, string> = {
  awaiting_input: "Waiting for your reply",
  awaiting_retry: "Waiting to retry",
  completed: "Done",
  escalated_human: "Human review needed",
  stopped_dnc: "Do not call",
};

const STATUS_STYLES: Record<string, string> = {
  awaiting_input: "bg-[#3158F5]/12 text-[#1d4ed8] ring-[#3158F5]/25",
  awaiting_retry: "bg-[#FF6B2C]/12 text-[#c2410c] ring-[#FF6B2C]/25",
  completed: "bg-[#C8FF18] text-[#111111] ring-[#111111]/15",
  escalated_human: "bg-[#FF6B2C] text-white ring-[#FF6B2C]/40",
  stopped_dnc: "bg-[#111111] text-white ring-[#111111]/30",
};

const DECISION_LABELS: Record<string, string> = {
  schedule: "Confirmed & Scheduled",
  waitlist: "Added to Waitlist",
  urgent_escalation: "Urgent Escalation",
  human_review: "Sent for Review",
  reject: "Unable to Schedule",
};

const DTMF_BUTTONS = [
  { key: "1", label: "Confirm", tone: "hover:bg-[#C8FF18] hover:text-[#111111]" },
  { key: "2", label: "Cancel", tone: "hover:bg-[#FF6B2C] hover:text-white" },
  { key: "3", label: "Reschedule", tone: "hover:bg-[#3158F5] hover:text-white" },
];

const QUICK_PROMPTS = [
  "Haan confirm hai",
  "AC cooling nahi kar raha, Indiranagar metro ke paas, 14:00-16:00 slot chahiye",
  "Switch on karte hi sparks aa rahe hain aur jalne ki smell hai",
  "Please don't call me again",
];

function getInitialSessionId(): string {
  try {
    const saved = localStorage.getItem(STORAGE_SESSION_KEY)?.trim();
    if (saved) return saved;
  } catch {
    // ignore storage errors
  }
  const fresh = createSessionId();
  try {
    localStorage.setItem(STORAGE_SESSION_KEY, fresh);
  } catch {
    // ignore storage errors
  }
  return fresh;
}

function getInitialVisitId(): number {
  try {
    const saved = localStorage.getItem(STORAGE_VISIT_KEY)?.trim();
    if (saved && /^\d+$/.test(saved) && Number(saved) > 0) return Number(saved);
  } catch {
    // ignore storage errors
  }
  return 1;
}

function nowTime(): string {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function formatVisitLabel(visit: VisitSummary): string {
  const status = visit.status.replace(/_/g, " ");
  return `${visit.appliance_type} • ${status.charAt(0).toUpperCase()}${status.slice(1)}`;
}

export function VoiceAgentTester() {
  // Kept internally for backend workflow continuity; never exposed as raw IDs in the UI.
  const [sessionId, setSessionId] = useState<string>(getInitialSessionId);
  const [selectedVisitId, setSelectedVisitId] = useState<number>(getInitialVisitId);
  const [visits, setVisits] = useState<VisitSummary[]>([]);
  const [backendStatus, setBackendStatus] = useState<"unknown" | "online" | "offline">("unknown");

  const [rawMessage, setRawMessage] = useState<string>("");
  const [entries, setEntries] = useState<ConversationEntry[]>([]);
  const [latestResponse, setLatestResponse] = useState<WorkflowV2TurnResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [voiceProcessing, setVoiceProcessing] = useState<boolean>(false);
  const [isSpeaking, setIsSpeaking] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const turnCounterRef = useRef<number>(0);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);

  const stopPlayback = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.src = "";
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setIsSpeaking(false);
  };

  useEffect(() => {
    return () => {
      stopPlayback();
    };
  }, []);

  const playBase64Audio = (base64: string, contentType: string) => {
    stopPlayback();
    try {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) {
        bytes[i] = binary.charCodeAt(i);
      }
      const blob = new Blob([bytes], { type: contentType || "audio/wav" });
      const url = URL.createObjectURL(blob);
      audioUrlRef.current = url;

      const player = new Audio(url);
      audioRef.current = player;

      player.onended = () => stopPlayback();
      player.onerror = () => {
        stopPlayback();
        setError("Could not play the voice reply. The text response is shown above.");
      };

      setIsSpeaking(true);
      void player.play().catch(() => {
        stopPlayback();
      });
    } catch {
      stopPlayback();
    }
  };

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_SESSION_KEY, sessionId);
    } catch {
      // ignore storage errors
    }
  }, [sessionId]);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_VISIT_KEY, String(selectedVisitId));
    } catch {
      // ignore storage errors
    }
  }, [selectedVisitId]);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [entries, loading]);

  useEffect(() => {
    let active = true;
    const loadContext = async () => {
      const [healthRes, visitItems] = await Promise.allSettled([
        workflowApi.checkHealth(),
        workflowApi.listVisits(30),
      ]);
      if (!active) return;

      setBackendStatus(healthRes.status === "fulfilled" ? "online" : "offline");

      if (visitItems.status === "fulfilled" && visitItems.value.length > 0) {
        setVisits(visitItems.value);
        setSelectedVisitId((current) =>
          visitItems.value.some((v) => v.id === current) ? current : visitItems.value[0].id
        );
      }
    };
    void loadContext();
    return () => {
      active = false;
    };
  }, []);

  const handleResetConversation = () => {
    stopPlayback();
    setSessionId(createSessionId());
    setEntries([]);
    setLatestResponse(null);
    setError(null);
    setRawMessage("");
    turnCounterRef.current = 0;
  };

  const handleVoiceAudio = async (audioBlob: Blob, filename: string) => {
    if (loading || voiceProcessing) return;
    stopPlayback();
    setError(null);
    setVoiceProcessing(true);

    const nextTurn = turnCounterRef.current + 1;
    turnCounterRef.current = nextTurn;

    try {
      const data = await workflowApi.runVoiceTurn({
        audioBlob,
        filename,
        sessionId,
        visitId: selectedVisitId,
      });

      const wf = data.workflow_response;
      setLatestResponse(wf);
      setBackendStatus("online");

      const agentAudio =
        data.tts_available && data.audio
          ? { base64: data.audio.audio_base64, contentType: data.audio.content_type }
          : null;

      setEntries((prev) => [
        ...prev,
        {
          id: `vc-${nextTurn}-${Date.now()}`,
          turnNumber: nextTurn,
          role: "customer",
          label: "You (Voice)",
          message: data.transcript,
          timestamp: nowTime(),
          meta: { viaVoice: true },
        },
        {
          id: `va-${nextTurn}-${Date.now()}`,
          turnNumber: nextTurn,
          role: "agent",
          label: "Shramii AI",
          message: wf.response_message || "Your request has been processed.",
          timestamp: nowTime(),
          audio: agentAudio,
          meta: {
            stage: wf.current_stage,
            status: wf.status,
            decision: wf.decision_result?.decision
              ? String(wf.decision_result.decision)
              : null,
          },
        },
      ]);

      if (agentAudio) {
        playBase64Audio(agentAudio.base64, agentAudio.contentType);
      }
    } catch (err) {
      const message =
        err instanceof ApiError && err.status === 0
          ? "Could not connect to Shramii right now. Please make sure the service is running."
          : err instanceof Error
          ? err.message
          : "Voice processing failed. You can still type your message below.";
      setError(message);
      if (err instanceof ApiError && err.status === 0) {
        setBackendStatus("offline");
      }
      setEntries((prev) => [
        ...prev,
        {
          id: `verr-${nextTurn}-${Date.now()}`,
          turnNumber: nextTurn,
          role: "system",
          label: "Voice unavailable",
          message,
          timestamp: nowTime(),
        },
      ]);
    } finally {
      setVoiceProcessing(false);
    }
  };

  const sendTurn = async (options: {
    text?: string;
    dtmf?: string | null;
    noAnswer?: boolean;
  }) => {
    const trimmedText = (options.text ?? rawMessage).trim();
    const dtmf = options.dtmf ?? null;
    const noAnswer = Boolean(options.noAnswer);

    if (!noAnswer && !dtmf && !trimmedText) {
      setError("Please type a message or choose a quick action.");
      return;
    }

    const nextTurn = turnCounterRef.current + 1;
    turnCounterRef.current = nextTurn;

    const payload: WorkflowV2TurnRequest = {
      session_id: sessionId,
      visit_id: selectedVisitId,
      raw_message: trimmedText || null,
      dtmf_input: dtmf,
      no_answer: noAnswer,
    };

    const customerSummary = noAnswer
      ? "Didn't answer the call"
      : dtmf && trimmedText
      ? `${trimmedText}`
      : dtmf === "1"
      ? "Confirmed booking"
      : dtmf === "2"
      ? "Requested cancellation"
      : dtmf === "3"
      ? "Requested reschedule"
      : trimmedText;

    setEntries((prev) => [
      ...prev,
      {
        id: `c-${nextTurn}-${Date.now()}`,
        turnNumber: nextTurn,
        role: "customer",
        label: "You",
        message: customerSummary,
        timestamp: nowTime(),
        meta: { dtmf, noAnswer },
      },
    ]);

    if (!options.dtmf && !options.noAnswer) {
      setRawMessage("");
    }
    setError(null);
    setLoading(true);

    try {
      const data = await workflowApi.runTurn(payload);
      setLatestResponse(data);
      setBackendStatus("online");

      setEntries((prev) => [
        ...prev,
        {
          id: `a-${nextTurn}-${Date.now()}`,
          turnNumber: nextTurn,
          role: "agent",
          label: "Shramii AI",
          message: data.response_message || "Your request has been processed.",
          timestamp: nowTime(),
          meta: {
            stage: data.current_stage,
            status: data.status,
            decision: data.decision_result?.decision
              ? String(data.decision_result.decision)
              : null,
          },
        },
      ]);
    } catch (err) {
      const message =
        err instanceof ApiError && err.status === 0
          ? "Could not connect to Shramii right now. Please make sure the service is running."
          : err instanceof Error
          ? err.message
          : "Something went wrong. Please try again.";
      setError(message);
      if (err instanceof ApiError && err.status === 0) {
        setBackendStatus("offline");
      }
      setEntries((prev) => [
        ...prev,
        {
          id: `err-${nextTurn}-${Date.now()}`,
          turnNumber: nextTurn,
          role: "system",
          label: "Unable to send",
          message,
          timestamp: nowTime(),
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleSubmitText = (e: React.FormEvent) => {
    e.preventDefault();
    void sendTurn({ text: rawMessage });
  };

  const decision = latestResponse?.decision_result ?? null;
  const stageClass =
    STAGE_STYLES[latestResponse?.current_stage ?? ""] ?? "bg-[#111111] text-white";
  const stageLabel =
    STAGE_LABELS[latestResponse?.current_stage ?? ""] ??
    latestResponse?.current_stage ??
    "";
  const statusClass =
    STATUS_STYLES[latestResponse?.status ?? ""] ??
    "bg-[#F7F6F3] text-[#111111] ring-[#111111]/15";
  const statusLabel =
    STATUS_LABELS[latestResponse?.status ?? ""] ?? latestResponse?.status ?? "";
  const decisionLabel =
    DECISION_LABELS[String(decision?.decision ?? "")] ??
    String(decision?.decision ?? "");

  return (
    <section id="tester" className="py-12 sm:py-16">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="flex flex-col justify-between gap-5 lg:flex-row lg:items-end">
          <div className="max-w-2xl">
            <div className="mb-3 inline-flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-[#111111] px-3 py-1 text-xs font-extrabold uppercase tracking-wider text-[#C8FF18]">
                Live Assistant
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-bold ${
                  backendStatus === "online"
                    ? "bg-[#C8FF18]/60 text-[#111111]"
                    : backendStatus === "offline"
                    ? "bg-[#FF6B2C]/15 text-[#c2410c]"
                    : "bg-white text-[#57534E] ring-1 ring-[#111111]/10"
                }`}
              >
                {backendStatus === "online" ? (
                  <Wifi className="h-3.5 w-3.5" />
                ) : (
                  <WifiOff className="h-3.5 w-3.5" />
                )}
                {backendStatus === "online"
                  ? "Connected"
                  : backendStatus === "offline"
                  ? "Offline"
                  : "Connecting..."}
              </span>
            </div>
            <h1 className="text-3xl font-extrabold tracking-[-0.03em] text-[#111111] sm:text-5xl">
              Try Shramii{" "}
              <span className="font-serif-italic font-normal text-[#3158F5]">
                live right now.
              </span>
            </h1>
            <p className="mt-3 text-base text-[#57534E]">
              Chat naturally in English, Hindi, or Hinglish—or use the quick buttons below to
              confirm, cancel, or reschedule a home appliance repair booking.
            </p>
          </div>

          <button
            type="button"
            onClick={handleResetConversation}
            className="inline-flex shrink-0 items-center gap-2 rounded-full bg-[#111111] px-5 py-2.5 text-xs font-bold text-white transition hover:bg-[#FF6B2C]"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            New Conversation
          </button>
        </div>

        <div className="mt-8 grid gap-6 lg:grid-cols-[1.25fr_0.75fr]">
          {/* LEFT: Live Conversation */}
          <div className="shramii-card flex flex-col overflow-hidden rounded-[32px]">
            {/* Clean Conversation Header */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#111111]/8 bg-[#F7F6F3] px-5 py-3.5">
              <div className="flex items-center gap-2.5">
                <span className="inline-flex h-2.5 w-2.5 rounded-full bg-[#22c55e]" />
                <span className="text-sm font-extrabold text-[#111111]">
                  Shramii Voice AI
                </span>
              </div>

              {visits.length > 0 && (
                <select
                  aria-label="Select appliance booking"
                  value={selectedVisitId}
                  onChange={(e) => {
                    setSelectedVisitId(Number(e.target.value));
                    handleResetConversation();
                  }}
                  className="rounded-full border border-[#111111]/12 bg-white px-3.5 py-1.5 text-xs font-bold text-[#111111] outline-none focus:border-[#3158F5]"
                >
                  {visits.map((v) => (
                    <option key={v.id} value={v.id}>
                      {formatVisitLabel(v)}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {/* Transcript Feed */}
            <div className="min-h-[360px] max-h-[460px] flex-1 space-y-4 overflow-y-auto bg-white p-5">
              {entries.length === 0 ? (
                <div className="flex h-full min-h-[300px] flex-col items-center justify-center rounded-[24px] border border-dashed border-[#111111]/15 bg-[#F7F6F3]/60 px-6 py-10 text-center">
                  <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#111111] text-[#C8FF18]">
                    <Bot className="h-6 w-6" />
                  </div>
                  <h2 className="mt-4 text-lg font-extrabold text-[#111111]">
                    Start a conversation
                  </h2>
                  <p className="mt-1.5 max-w-sm text-sm text-[#57534E]">
                    Say hello, confirm your visit, describe an appliance problem, or tap one of the
                    quick replies below.
                  </p>
                </div>
              ) : (
                entries.map((entry) => {
                  const isAgent = entry.role === "agent";
                  const isSystem = entry.role === "system";
                  return (
                    <div
                      key={entry.id}
                      className={`flex gap-3 ${
                        isAgent
                          ? "justify-start"
                          : isSystem
                          ? "justify-center"
                          : "justify-end"
                      }`}
                    >
                      {isAgent && (
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#111111] text-[#C8FF18]">
                          <Bot className="h-4 w-4" />
                        </div>
                      )}
                      <div
                        className={`max-w-[85%] rounded-[22px] px-4 py-3 ${
                          isSystem
                            ? "border border-[#FF6B2C]/30 bg-[#FF6B2C]/10 text-[#9a3412]"
                            : isAgent
                            ? "rounded-tl-md bg-[#F7F6F3] text-[#111111] ring-1 ring-[#111111]/8"
                            : "rounded-tr-md bg-[#3158F5] text-white"
                        }`}
                      >
                        <div className="mb-1 flex items-center gap-2 text-[11px] font-bold opacity-75">
                          {entry.meta?.viaVoice && <Mic className="h-3 w-3" />}
                          <span>{entry.label}</span>
                          <span>•</span>
                          <span>{entry.timestamp}</span>
                        </div>
                        <p className="whitespace-pre-wrap text-sm leading-relaxed">
                          {entry.message}
                        </p>
                        {isAgent && entry.audio && (
                          <button
                            type="button"
                            onClick={() =>
                              playBase64Audio(entry.audio!.base64, entry.audio!.contentType)
                            }
                            className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1 text-[11px] font-bold text-[#111111] ring-1 ring-[#111111]/10 transition hover:bg-[#C8FF18]"
                          >
                            {isSpeaking ? (
                              <Volume2 className="h-3 w-3 text-[#8337ED]" />
                            ) : (
                              <Play className="h-3 w-3" />
                            )}
                            Play reply
                          </button>
                        )}
                      </div>
                      {entry.role === "customer" && (
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#C8FF18] text-[#111111]">
                          <User className="h-4 w-4" />
                        </div>
                      )}
                    </div>
                  );
                })
              )}

              {(loading || voiceProcessing) && (
                <div className="flex items-center gap-3">
                  <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#111111] text-[#C8FF18]">
                    <Loader2 className="h-4 w-4 animate-spin" />
                  </div>
                  <div className="rounded-2xl bg-[#F7F6F3] px-4 py-2.5 text-sm font-medium text-[#57534E]">
                    {voiceProcessing ? "Transcribing & replying..." : "Shramii is replying..."}
                  </div>
                </div>
              )}
              <div ref={transcriptEndRef} />
            </div>

            {/* Error Banner */}
            {error && (
              <div className="mx-5 mb-3 flex items-start gap-2.5 rounded-2xl border border-[#FF6B2C]/35 bg-[#FF6B2C]/10 px-4 py-3 text-xs font-semibold text-[#9a3412]">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {/* Quick Actions + Message Input */}
            <div className="border-t border-[#111111]/8 bg-[#F7F6F3] p-5">
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <span className="mr-1 text-[11px] font-extrabold uppercase tracking-wider text-[#57534E]">
                  Quick actions:
                </span>
                {DTMF_BUTTONS.map((btn) => (
                  <button
                    key={btn.key}
                    type="button"
                    disabled={loading}
                    onClick={() => void sendTurn({ dtmf: btn.key, text: "" })}
                    className={`rounded-full border border-[#111111]/12 bg-white px-3.5 py-1.5 text-xs font-bold text-[#111111] transition disabled:opacity-50 ${btn.tone}`}
                  >
                    {btn.label}
                  </button>
                ))}
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void sendTurn({ noAnswer: true, text: "" })}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#111111]/12 bg-white px-3.5 py-1.5 text-xs font-bold text-[#111111] transition hover:bg-[#111111] hover:text-white disabled:opacity-50"
                >
                  <PhoneOff className="h-3.5 w-3.5" />
                  No Answer
                </button>
              </div>

              <form onSubmit={handleSubmitText} className="flex flex-wrap items-center gap-2.5 sm:flex-nowrap">
                <VoiceControls
                  disabled={loading}
                  isProcessing={voiceProcessing}
                  isSpeaking={isSpeaking}
                  onAudioRecorded={(blob, filename) => void handleVoiceAudio(blob, filename)}
                  onStopPlayback={stopPlayback}
                  onError={(msg) => setError(msg)}
                />
                <input
                  type="text"
                  value={rawMessage}
                  onChange={(e) => setRawMessage(e.target.value)}
                  disabled={loading || voiceProcessing}
                  placeholder="Type or tap mic for Hindi, English, or Hinglish..."
                  className="min-w-0 flex-1 rounded-full border border-[#111111]/15 bg-white px-5 py-3 text-sm font-medium text-[#111111] outline-none placeholder:text-[#57534E]/70 focus:border-[#3158F5] disabled:opacity-60"
                />
                <button
                  type="submit"
                  disabled={loading || voiceProcessing}
                  className="inline-flex shrink-0 items-center justify-center gap-2 rounded-full bg-[#111111] px-6 py-3 text-sm font-bold text-white transition hover:bg-[#3158F5] disabled:opacity-50"
                >
                  {loading ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Send className="h-4 w-4" />
                  )}
                  Send
                </button>
              </form>

              <div className="mt-3 flex flex-wrap gap-1.5">
                {QUICK_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => setRawMessage(prompt)}
                    className="rounded-full bg-white/90 px-3 py-1 text-[11px] font-medium text-[#57534E] ring-1 ring-[#111111]/8 transition hover:bg-[#C8FF18]/50 hover:text-[#111111]"
                  >
                    + {prompt.length > 42 ? `${prompt.slice(0, 42)}…` : prompt}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* RIGHT: Clean Status & Booking Summary */}
          <div className="space-y-5">
            <div className="shramii-card rounded-[28px] p-6">
              <h2 className="text-sm font-extrabold uppercase tracking-wider text-[#57534E]">
                Conversation Status
              </h2>

              {!latestResponse ? (
                <p className="mt-4 rounded-2xl bg-[#F7F6F3] p-4 text-sm text-[#57534E]">
                  Start chatting to see your live booking progress and updates here.
                </p>
              ) : (
                <div className="mt-4 space-y-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full px-3.5 py-1.5 text-xs font-extrabold tracking-wide ${stageClass}`}
                    >
                      {stageLabel}
                    </span>
                    <span
                      className={`rounded-full px-3 py-1.5 text-xs font-bold ring-1 ${statusClass}`}
                    >
                      {statusLabel}
                    </span>
                  </div>

                  {latestResponse.escalation_reason && (
                    <div className="flex items-start gap-2 rounded-2xl bg-[#FF6B2C]/12 p-3.5 text-xs font-semibold text-[#9a3412]">
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                      <div>
                        <p className="uppercase tracking-wider">Priority Alert</p>
                        <p className="mt-0.5 font-medium">{latestResponse.escalation_reason}</p>
                      </div>
                    </div>
                  )}

                  {latestResponse.dnc_requested && (
                    <div className="rounded-2xl bg-[#111111] p-3.5 text-xs font-semibold text-white">
                      Do-Not-Call preference recorded. No further calls will be placed.
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="shramii-card rounded-[28px] p-6">
              <h2 className="text-sm font-extrabold uppercase tracking-wider text-[#57534E]">
                Booking Update
              </h2>

              {!decision ? (
                <p className="mt-4 rounded-2xl bg-[#F7F6F3] p-4 text-sm text-[#57534E]">
                  Once we have your issue details and preferred time, your booking confirmation
                  will appear here.
                </p>
              ) : (
                <div className="mt-4 space-y-3 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded-full bg-[#111111] px-3 py-1 text-xs font-extrabold text-[#C8FF18]">
                      {decisionLabel}
                    </span>
                    {decision.scheduled_date && (
                      <span className="text-xs font-bold text-[#57534E]">
                        {decision.scheduled_date}
                      </span>
                    )}
                  </div>

                  {decision.reason && (
                    <p className="rounded-2xl bg-[#F7F6F3] p-3.5 text-xs leading-relaxed text-[#111111]">
                      {decision.reason}
                    </p>
                  )}

                  <dl className="grid grid-cols-2 gap-2.5 text-xs">
                    {decision.assigned_slot && (
                      <div className="rounded-xl bg-[#F7F6F3] p-2.5">
                        <dt className="font-bold text-[#57534E]">Time Slot</dt>
                        <dd className="mt-0.5 font-extrabold text-[#111111]">
                          {decision.assigned_slot}
                        </dd>
                      </div>
                    )}
                    {decision.technician_name && (
                      <div className="rounded-xl bg-[#F7F6F3] p-2.5">
                        <dt className="font-bold text-[#57534E]">Technician</dt>
                        <dd className="mt-0.5 font-extrabold text-[#111111]">
                          {decision.technician_name}
                        </dd>
                      </div>
                    )}
                    {decision.waitlist_position != null && (
                      <div className="rounded-xl bg-[#06B6D4]/15 p-2.5">
                        <dt className="font-bold text-[#0e7490]">Waitlist Position</dt>
                        <dd className="mt-0.5 font-extrabold text-[#111111]">
                          #{decision.waitlist_position}
                        </dd>
                      </div>
                    )}
                  </dl>

                  {decision.suggested_alternatives &&
                    decision.suggested_alternatives.length > 0 && (
                      <div>
                        <p className="text-[11px] font-extrabold uppercase tracking-wider text-[#57534E]">
                          Other Available Slots
                        </p>
                        <div className="mt-1.5 space-y-1.5">
                          {decision.suggested_alternatives.map((alt, idx) => (
                            <div
                              key={idx}
                              className="flex items-center justify-between rounded-xl bg-[#F7F6F3] px-3 py-2 text-xs font-semibold"
                            >
                              <span>{alt.time_slot}</span>
                              <span className="text-[#57534E]">{alt.technician_name}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
