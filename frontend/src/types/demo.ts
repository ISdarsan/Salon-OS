/** Demo screens: shelf vision, scenario cases and measured KPIs. The server decides everything; these are its shapes. */

export interface ShelfZone {
  id: string
  product_id: string
  name: string
  x0: string
  y0: string
  x1: string
  y1: string
}

export interface ShelfPhoto {
  id: string
  branch_id: string
  status: string
  reject_reason: string | null
  error_code: string | null
  quality: Record<string, unknown>
  model_version: string | null
  uploaded_at: string
  processed_at: string | null
  retain_until: string
  deleted_at: string | null
}

export interface ZoneObservation {
  observation_id: string
  zone_id: string | null
  zone_name: string | null
  product_id: string
  product_name: string
  counted_units: number
  mean_score: number | null
  boxes: unknown[] | null
  verified_units: number | null
  model_version: string | null
  ledger_quantity: string
}

export interface ShelfPhotoDetail extends ShelfPhoto {
  observations: ZoneObservation[]
  note: string
}

export interface VisionAccuracy {
  verified: number
  unverified: number
  verified_share: number | null
  confirmed: number
  corrected: number
  correction_rate: number | null
  within_one_rate: number | null
  mean_absolute_error: number
  target_within_one: number
}

export type CaseStatus = 'open' | 'running' | 'ready' | 'failed' | string

export interface CaseSummary {
  id: string
  branch_id: string
  scenario: string
  title: string
  status: CaseStatus
  detected_at: string
  started_at: string | null
  finished_at: string | null
}

export interface CaseChild {
  agent_key: string
  status: string
  run_id: string
  started_at: string | null
  finished_at: string | null
  error_code: string | null
  case_reasoning: Record<string, unknown> | null
}

export interface CaseStep {
  position: number
  agent_key: string
  reason: string
  status: string
  run_id: string | null
  started_at: string | null
  finished_at: string | null
  error_code: string | null
  children: CaseChild[]
}

export interface CaseProposal {
  id: string
  action_key: string
  summary: string
  status: string
  agent_key: string
}

export interface TraceEvent {
  n: number
  actor: string
  event: string
  detail: string
}

export interface CaseConflict {
  kind: string
  agents: string[]
  description: string
  evidence: string[]
  resolution: string
}

export interface CaseEscalation {
  code: string
  to: 'Manager' | 'Admin'
  detail: string
}

export interface CaseOversight {
  scenario: string
  routing: { agent: string; why: string }[]
  conflicts: CaseConflict[]
  escalations: CaseEscalation[]
  trace: TraceEvent[]
}

export interface CaseDetail extends CaseSummary {
  findings: Record<string, unknown>
  steps: CaseStep[]
  proposals: CaseProposal[]
  oversight: CaseOversight | null
}

export interface AgentKpis {
  cases: { total: number; by_scenario: Record<string, Record<string, number>> }
  proposals: {
    total: number
    pending: number
    approved: number
    rejected: number
    executed: number
    approval_rate: number | null
  }
  timing: { cases_with_recommendation: number; median_seconds: number | null; max_seconds: number | null }
  routing: { proposals: number; as_designed: number; rate: number | null }
  safety: { duplicate_executions: number; unauthorized_decisions: number; denied_tool_calls: number }
  model: { calls: number; fallbacks_or_failures: number; mean_ms: number; external_calls: number }
}
