export interface WorkflowV2TurnRequest {
  session_id: string;
  visit_id?: number | null;
  raw_message?: string | null;
  dtmf_input?: string | null;
  no_answer?: boolean;
  message_id?: string | null;
  reference_date?: string | null;
  max_retries?: number;
  max_detail_turns?: number;
}

export interface SlotAlternative {
  time_slot: string;
  technician_id: number;
  technician_name: string;
}

export interface CallingResult {
  final_outcome?: string;
  intent?: string;
  proposed_action?: string;
  dnc_requested?: boolean;
  requires_human_review?: boolean;
  reason?: string | null;
  confidence?: number | null;
  [key: string]: unknown;
}

export interface DetailResult {
  ready_for_decision?: boolean;
  urgency_flag?: boolean;
  human_escalation_required?: boolean;
  escalation_reason?: string | null;
  next_question?: string | null;
  missing_fields?: string[];
  handoff_payload?: Record<string, unknown> | null;
  [key: string]: unknown;
}

export type DecisionType =
  | "schedule"
  | "waitlist"
  | "urgent_escalation"
  | "human_review"
  | "reject";

export interface DecisionResult {
  call_id?: string;
  visit_id?: number;
  customer_id?: number;
  decision?: DecisionType | string;
  reason?: string;
  scheduled_date?: string | null;
  requested_slot?: string | null;
  assigned_slot?: string | null;
  technician_id?: number | null;
  technician_name?: string | null;
  assignment_source?: string | null;
  suggested_alternatives?: SlotAlternative[];
  waitlist_backfill_candidate_id?: number | null;
  waitlist_position?: number | null;
  requires_human_review?: boolean;
  decided_at?: string;
  [key: string]: unknown;
}

export interface WorkflowV2TurnResponse {
  session_id: string;
  visit_id: number | null;
  current_stage: string;
  status: string;
  awaiting_customer_input: boolean;
  dnc_requested: boolean;
  urgency_flag: boolean;
  requires_human_review: boolean;
  escalation_reason: string | null;
  response_message: string;
  calling_result: CallingResult | null;
  detail_result: DetailResult | null;
  decision_result: DecisionResult | null;
  warnings: string[];
}

export interface VisitSummary {
  id: number;
  customer_id: number;
  scheduled_date: string;
  time_slot: string;
  appliance_type: string;
  issue_description: string;
  status: string;
  priority: string;
  customer?: {
    id: number;
    name: string;
    phone: string;
    preferred_language: string;
  } | null;
}

export interface TtsAudioResponse {
  audio_base64: string;
  content_type: string;
  provider: "sarvam" | "browser_fallback";
  warnings: string[];
}

export interface VoiceTurnResponse {
  transcript: string;
  language_code: string;
  workflow_response: WorkflowV2TurnResponse;
  audio: TtsAudioResponse | null;
  tts_available: boolean;
  warnings: string[];
}

export interface ConversationEntry {
  id: string;
  turnNumber: number;
  role: "customer" | "agent" | "system";
  label: string;
  message: string;
  timestamp: string;
  audio?: {
    base64: string;
    contentType: string;
  } | null;
  meta?: {
    dtmf?: string | null;
    noAnswer?: boolean;
    stage?: string;
    status?: string;
    decision?: string | null;
    viaVoice?: boolean;
  };
}
