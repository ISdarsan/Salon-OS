/** Phase 12 agent API shapes. The backend decides what is allowed; these are only what it returns. */

export type RunStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'
export type ProposalStatus = 'pending' | 'approved' | 'rejected'
export type Risk = 'advisory' | 'consequential'

export interface ProposableAction {
  key: string
  risk: Risk | string
  required_permission: string | null
}

export interface AgentInfo {
  key: string
  name: string
  description: string
  version: string
  /** The registry flag. */
  enabled: boolean
  /** The owner's opt-in for this organization (no row = false). */
  enabled_for_organization: boolean
  /** Usable right now: opted in, enabled and the global kill switch is off. */
  available: boolean
  unavailable_reason: 'global_kill_switch' | 'registry_disabled' | 'not_enabled_for_organization' | null
  kill_switch_active: boolean
  allowed_tools: string[]
  data_permissions: string[]
  proposable_actions: ProposableAction[]
  orchestrates: string[]
  /** JSON schema of the validated input, when the agent declares one. */
  input_schema: JsonSchema | null
}

export interface JsonSchemaProperty {
  type?: string
  title?: string
  description?: string
  default?: unknown
  minimum?: number
  maximum?: number
  enum?: string[]
  anyOf?: { type?: string; format?: string; enum?: string[] }[]
  format?: string
  maxLength?: number
}

export interface JsonSchema {
  properties?: Record<string, JsonSchemaProperty>
  required?: string[]
}

export interface ToolCall {
  attempt: number
  seq: number
  tool_key: string
  outcome: 'succeeded' | 'denied' | 'failed'
  arguments: Record<string, unknown>
  result_summary: Record<string, unknown> | null
  error_code: string | null
  created_at: string
}

export interface Proposal {
  id: string
  organization_id: string
  branch_id: string
  run_id: string
  agent_key: string
  action_key: string
  summary: string
  payload: Record<string, unknown>
  required_permission: string | null
  risk: Risk | string
  status: ProposalStatus
  requested_by: string
  decided_by: string | null
  decided_at: string | null
  decision_note: string | null
  created_at: string
}

export interface RunSummary {
  id: string
  organization_id: string
  branch_id: string
  parent_run_id: string | null
  agent_key: string
  agent_version: string
  status: RunStatus
  requested_by: string
  attempt: number
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
  error_code: string | null
  error_message: string | null
  created_at: string
}

/** One language-model attempt made by a run: counts and timings only (the server keeps no prompt or answer). */
export interface LlmCall {
  attempt: number
  seq: number
  purpose: string
  provider: string
  model: string
  tier: string
  external: boolean
  outcome: string
  error_code: string | null
  prompt_tokens: number
  completion_tokens: number
  ttft_ms: number | null
  total_ms: number
  load_ms: number | null
  fallback_from: string | null
  cost_micro_usd: number | null
  note: string | null
  created_at: string
}

/** What the model said about one item AFTER the code checked it against the facts. */
export interface ItemAnalysis {
  priority: 'high' | 'medium' | 'low'
  note: string
  uncertainty: string
  confidence: string
  propose: boolean
  /** "code" = the model's wording was rejected or missing, so the code's own evidence is shown instead. */
  source: 'model' | 'code'
  draft: string | null
}

export interface ValidationIssue {
  code: string
  ref: string | null
  detail: string
}

/** Proof of how a result was produced: whether a model was used, which one, how long, and what the code rejected. */
export interface ReasoningMeta {
  mode: 'llm' | 'skipped_no_candidates'
  provider: string | null
  model: string | null
  tier: string | null
  prompt_tokens: number
  completion_tokens: number
  ttft_ms: number | null
  total_ms: number
  load_ms: number | null
  calls: number
  fallback_used: boolean
  tool_plan: string[] | null
  summary_source: 'model' | 'code'
  candidates_reasoned: number
  candidates_total: number
  issues: ValidationIssue[]
}

export interface RunDetail extends RunSummary {
  input: Record<string, unknown>
  result: AgentResult | null
  tool_calls: ToolCall[]
  proposals: Proposal[]
  llm_calls?: LlmCall[]
}

export interface Limitation {
  code: string
  message: string
}

export interface Freshness {
  data_read_at: string
  window_start?: string | null
  window_end?: string | null
  note?: string | null
}

/** What every business agent returns; the agent-specific lists are read defensively by the result view. */
export interface AgentResult {
  agent?: string
  summary?: string
  status?: 'ok' | 'partial' | 'no_data'
  outcome?: 'complete' | 'partial' | 'unsupported'
  limitations?: Limitation[]
  freshness?: Freshness
  reasoning?: ReasoningMeta
  next_steps?: string[]
  [key: string]: unknown
}

export interface Paged<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}
