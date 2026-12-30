export type CaseStatus =
  | "new"
  | "analyzing"
  | "in_progress"
  | "delegated"
  | "waiting_internal"
  | "waiting_external"
  | "resolved"
  | "closed"
  | "archived"
  // Cerebro v1 (solo aparecen con BRAIN_V1_ENABLED en el backend)
  | "scheduled"
  | "no_action"
  | "needs_review"
  // Valor futuro o no reconocido: el caso sigue visible.
  | "unknown";

export type CasePriority =
  | "low"
  | "normal"
  | "high"
  | "critical"
  | "unknown";

export type IntelligentCase = {
  id: string;
  title: string;
  case_type: string;
  status: CaseStatus;
  priority: CasePriority;
  risk_score: number;
  confidence: number;
  summary: string | null;
  requested_action: string | null;
  requester_name: string | null;
  requester_email: string | null;
  current_owner_email: string | null;
  waiting_on: "internal" | "external" | "none" | "unknown";
  opened_at: string;
  last_activity_at: string;
  due_at: string | null;
  event_at?: string | null;
  resolved_at: string | null;
  source_count: number;
  reminder_count: number;
};

export type CaseEvent = {
  id: string;
  case_id: string;
  message_id: string | null;
  event_type: string;
  level: number;
  title: string;
  description: string | null;
  actor_type: string;
  actor_identifier: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
};

export type CaseDashboardMetrics = {
  total_open: number;
  critical: number;
  waiting_internal: number;
  waiting_external: number;
  overdue: number;
  resolved_today: number;
  unread_notifications: number;
  scheduled?: number;
  needs_review?: number;
  no_action?: number;
  unknown?: number;
};

export type CaseDashboardResponse = {
  status: string;
  metrics: CaseDashboardMetrics;
  attention: IntelligentCase[];
  recent_events: CaseEvent[];
};

export type FullSyncPageResponse = {
  status: string;
  sync: {
    status: string;
    email: string | null;
    page_found: number;
    inserted: number;
    duplicates: number;
    errors: number;
    next_page_token: string | null;
    has_more: boolean;
  };
};

export type CaseProcessResponse = {
  status: string;
  found: number;
  processed: number;
  created_cases: number;
  linked_to_existing: number;
  errors: number;
};

export type FullSyncProgress = {
  running: boolean;
  currentBatch: number;
  pagesCompleted: number;
  found: number;
  inserted: number;
  duplicates: number;
  processed: number;
  createdCases: number;
  linkedCases: number;
  errors: number;
  completed: boolean;
};
