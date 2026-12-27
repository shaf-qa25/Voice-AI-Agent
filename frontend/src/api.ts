import type {
  ApiHealth,
  HumanReviewDetail,
  HumanReviewSummary,
  RagResponse,
  ScheduleItem,
  Technician,
  TechnicianAvailability,
  Visit,
  WaitingListItem,
  WorkflowTurnResponse,
} from "./types";

const BASE = import.meta.env.VITE_API_BASE_URL || "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      // ignore non-JSON body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<ApiHealth>("/api/health"),
  visits: (limit = 50) => request<{ items: Visit[]; total: number }>(`/api/visits?limit=${limit}`),
  technicians: () => request<Technician[]>("/api/technicians"),
  technicianAvailability: (techId: number, date?: string) =>
    request<TechnicianAvailability>(
      `/api/technicians/${techId}/availability${date ? `?scheduled_date=${date}` : ""}`
    ),
  waitingList: () => request<WaitingListItem[]>("/api/waiting-list"),
  workflowTurn: (payload: {
    customer_id: number;
    visit_id: number;
    thread_id: string;
    customer_input?: string;
    input_type: "dtmf" | "no_answer" | "changed_mind" | "free_text" | "faq";
    language?: "english" | "hindi" | "hinglish";
  }) =>
    request<WorkflowTurnResponse>("/api/workflow/turn", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  schedule: (date?: string) =>
    request<ScheduleItem[]>(`/api/schedule${date ? `?scheduled_date=${date}` : ""}`),
  buildSchedule: (scheduled_date: string) =>
    request<{
      total_visits_evaluated: number;
      assigned_count: number;
      waiting_list_filled_count: number;
      escalated_count: number;
      cancelled_count: number;
    }>("/api/schedule/build", {
      method: "POST",
      body: JSON.stringify({ scheduled_date }),
    }),
  queryRag: (question: string, language: "english" | "hindi" | "hinglish" = "english") =>
    request<RagResponse>("/api/rag/query", {
      method: "POST",
      body: JSON.stringify({ question, language }),
    }),
  humanReviewList: () => request<HumanReviewSummary[]>("/api/human-review"),
  humanReviewDetail: (visitId: number) =>
    request<HumanReviewDetail>(`/api/human-review/${visitId}`),
  resolveHumanReview: (
    visitId: number,
    payload: {
      action: "assign_slot" | "cancel_visit" | "mark_dnc" | "close_resolved" | "keep_escalated";
      note: string;
      technician_id?: number;
      time_slot?: string;
    }
  ) =>
    request<{ visit_id: number; action: string; visit_status: string; message: string }>(
      `/api/human-review/${visitId}/resolve`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
};
