export interface CustomerSummary {
  id: number;
  name: string;
  phone: string;
  address: string;
  landmark: string | null;
  preferred_language: "english" | "hindi" | "hinglish";
  do_not_call: boolean;
}

export interface Visit {
  id: number;
  customer_id: number;
  scheduled_date: string;
  time_slot: string;
  appliance_type: string;
  issue_description: string | null;
  status: string;
  priority: string;
  updated_at: string;
  customer: CustomerSummary | null;
}

export interface Technician {
  id: number;
  name: string;
  phone: string;
  skills: string[];
  available_slots: string[];
  is_active: boolean;
}

export interface TechnicianAvailability {
  technician_id: number;
  technician_name: string;
  scheduled_date: string;
  skills: string[];
  slots: { time_slot: string; available: boolean; visit_id: number | null }[];
}

export interface WaitingListItem {
  id: number;
  customer_id: number;
  customer_name: string | null;
  customer_phone: string | null;
  appliance_type: string;
  issue_description: string | null;
  preferred_date: string;
  preferred_slot: string;
  priority: string;
  status: string;
}

export interface SlotAlternative {
  time_slot: string;
  technician_id: number;
  technician_name: string;
}

export interface WorkflowTurnResponse {
  thread_id: string;
  visit_id: number;
  customer_id: number;
  status: string;
  current_step: string;
  agent_message: string;
  next_action_required: string;
  awaiting_customer_input: boolean;
  scheduling_completed: boolean;
  extracted_details: Record<string, unknown> | null;
  scheduling_result: Record<string, unknown> | null;
  rag_result: Record<string, unknown> | null;
  escalation_required: boolean;
  escalation_reason: string | null;
  alternatives: SlotAlternative[];
}

export interface ScheduleItem {
  id: number;
  visit_id: number;
  technician_id: number;
  technician_name: string | null;
  customer_id: number;
  customer_name: string | null;
  customer_phone: string | null;
  appliance_type: string | null;
  scheduled_date: string;
  time_slot: string;
  assignment_source: string;
  status: string;
  decision_reason: string;
}

export interface RagSource {
  chunk_id: number;
  source_doc: string;
  section_title: string;
  chunk_index: number;
  content: string;
  similarity: number;
}

export interface RagResponse {
  question: string;
  answer: string;
  answered_from_context: boolean;
  escalation_required: boolean;
  escalation_reason: string | null;
  top_similarity: number;
  sources: RagSource[];
}

export interface HumanReviewSummary {
  visit_id: number;
  customer_id: number;
  customer_name: string;
  customer_phone: string;
  appliance_type: string;
  scheduled_date: string;
  time_slot: string;
  priority: string;
  status: string;
  escalation_reason: string | null;
  updated_at: string;
}

export interface HumanReviewDetail {
  visit: Visit;
  escalation_reason: string | null;
  call_transcripts: Record<string, unknown>[];
  extracted_details: Record<string, unknown>[];
  decision_logs: Record<string, unknown>[];
}

export interface ApiHealth {
  status: string;
  services: Record<string, string>;
}
