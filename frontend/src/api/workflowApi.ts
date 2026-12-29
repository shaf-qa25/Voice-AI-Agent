import type {
  VisitSummary,
  VoiceTurnResponse,
  WorkflowV2TurnRequest,
  WorkflowV2TurnResponse,
} from "../types/workflow";

const RAW_BASE = import.meta.env.VITE_API_BASE_URL?.trim() ?? "";
export const API_BASE_URL = RAW_BASE.replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  const fallback = `Request failed with HTTP ${response.status} (${response.statusText || "Error"}).`;
  try {
    const body = (await response.json()) as { detail?: unknown; message?: unknown };
    if (typeof body?.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body?.detail)) {
      return body.detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            const loc = Array.isArray((item as { loc?: unknown }).loc)
              ? (item as { loc: unknown[] }).loc.slice(1).join(".")
              : "";
            const msg = String((item as { msg: unknown }).msg);
            return loc ? `${loc}: ${msg}` : msg;
          }
          return JSON.stringify(item);
        })
        .join(" | ");
    }
    if (typeof body?.message === "string" && body.message.trim()) {
      return body.message;
    }
    return fallback;
  } catch {
    return fallback;
  }
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    const msg =
      err instanceof Error
        ? err.message
        : "Unable to reach the backend server.";
    throw new ApiError(
      0,
      `Network error reaching ${url || path}: ${msg}. Verify the FastAPI server is running and VITE_API_BASE_URL is configured.`
    );
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response);
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

export const workflowApi = {
  runTurn(payload: WorkflowV2TurnRequest): Promise<WorkflowV2TurnResponse> {
    return apiRequest<WorkflowV2TurnResponse>("/api/v2/workflow/turn", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async runVoiceTurn(params: {
    audioBlob: Blob;
    filename: string;
    sessionId: string;
    visitId?: number | null;
    languageCode?: string;
  }): Promise<VoiceTurnResponse> {
    const url = `${API_BASE_URL}/api/v2/voice/turn`;
    const formData = new FormData();
    formData.append("file", params.audioBlob, params.filename);
    formData.append("session_id", params.sessionId);
    if (params.visitId != null && params.visitId > 0) {
      formData.append("visit_id", String(params.visitId));
    }
    if (params.languageCode) {
      formData.append("language_code", params.languageCode);
    }

    let response: Response;
    try {
      // Do not set Content-Type manually so browser supplies the multipart boundary.
      response = await fetch(url, {
        method: "POST",
        body: formData,
      });
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Unable to reach the backend server.";
      throw new ApiError(
        0,
        `Network error reaching ${url || "/api/v2/voice/turn"}: ${msg}.`
      );
    }

    if (!response.ok) {
      const detail = await parseErrorDetail(response);
      throw new ApiError(response.status, detail);
    }

    return (await response.json()) as VoiceTurnResponse;
  },

  async listVisits(limit = 30): Promise<VisitSummary[]> {
    const data = await apiRequest<{ items: VisitSummary[]; total: number }>(
      `/api/visits?limit=${limit}`
    );
    return Array.isArray(data?.items) ? data.items : [];
  },

  async checkHealth(): Promise<{ status: string }> {
    return apiRequest<{ status: string }>("/api/health");
  },
};

export function createSessionId(): string {
  const randomPart =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID().slice(0, 8)
      : Math.random().toString(36).slice(2, 10);
  return `shramii-web-${Date.now()}-${randomPart}`;
}
