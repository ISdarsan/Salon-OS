import type { AgentInfo, Paged, Proposal, RunDetail, RunStatus, RunSummary } from '@/types/agents'
import { apiGet, apiPost, apiPut } from './apiClient'

const base = (org: string) => `/api/v1/organizations/${org}`

/** One Idempotency-Key per user action, so a double click or a retry never starts a second run. */
export function newIdempotencyKey(): string {
  return `ui-${crypto.randomUUID()}`
}

/**
 * Agents. The server decides who may do what (permissions, branch scope, organization opt-in, kill switch, approval
 * rules); these calls only name an agent, a branch and a validated input. Nothing here can grant or assume a right.
 */
export const agentsApi = {
  list: (org: string, signal?: AbortSignal) =>
    apiGet<AgentInfo[]>(`${base(org)}/agents`, signal ? { signal } : {}),
  setEnabled: (org: string, agentKey: string, enabled: boolean) =>
    apiPut<{ agent_key: string; enabled: boolean }>(`${base(org)}/agents/${agentKey}/enablement`, { enabled }),
  createRun: (
    org: string,
    branchId: string,
    agentKey: string,
    input: Record<string, unknown>,
    idempotencyKey: string,
  ) =>
    apiPost<RunDetail>(
      `${base(org)}/branches/${branchId}/agent-runs`,
      { agent_key: agentKey, input },
      { headers: { 'Idempotency-Key': idempotencyKey } },
    ),
  execute: (org: string, runId: string) => apiPost<RunDetail>(`${base(org)}/agent-runs/${runId}/execute`),
  cancel: (org: string, runId: string) => apiPost<RunDetail>(`${base(org)}/agent-runs/${runId}/cancel`),
  retry: (org: string, runId: string) => apiPost<RunDetail>(`${base(org)}/agent-runs/${runId}/retry`),
  runs: (
    org: string,
    filter: { branchId?: string; status?: RunStatus; limit?: number; offset?: number },
    signal?: AbortSignal,
  ) =>
    apiGet<Paged<RunSummary>>(`${base(org)}/agent-runs`, {
      params: {
        ...(filter.branchId ? { branch_id: filter.branchId } : {}),
        ...(filter.status ? { status: filter.status } : {}),
        limit: filter.limit ?? 10,
        offset: filter.offset ?? 0,
      },
      ...(signal ? { signal } : {}),
    }),
  run: (org: string, runId: string, signal?: AbortSignal) =>
    apiGet<RunDetail>(`${base(org)}/agent-runs/${runId}`, signal ? { signal } : {}),
  proposals: (
    org: string,
    filter: { branchId?: string; status?: string; limit?: number; offset?: number },
    signal?: AbortSignal,
  ) =>
    apiGet<Paged<Proposal>>(`${base(org)}/agent-proposals`, {
      params: {
        ...(filter.branchId ? { branch_id: filter.branchId } : {}),
        ...(filter.status ? { status: filter.status } : {}),
        limit: filter.limit ?? 25,
        offset: filter.offset ?? 0,
      },
      ...(signal ? { signal } : {}),
    }),
  decide: (org: string, proposalId: string, approve: boolean, note: string | null) =>
    apiPost<Proposal>(`${base(org)}/agent-proposals/${proposalId}/${approve ? 'approve' : 'reject'}`, {
      note: note && note.trim() ? note.trim() : null,
    }),
}
