import type {
  AgentKpis,
  CaseDetail,
  CaseSummary,
  ShelfPhoto,
  ShelfPhotoDetail,
  ShelfZone,
  VisionAccuracy,
} from '@/types/demo'
import { apiGet, apiPost, apiRequest } from './apiClient'

const org = (id: string) => `/api/v1/organizations/${id}`
const branch = (id: string, branchId: string) => `${org(id)}/branches/${branchId}`

/** Shelf vision. A count is evidence: nothing here changes stock; a person's verified count does, through an approval. */
export const visionApi = {
  zones: (o: string, b: string, signal?: AbortSignal) =>
    apiGet<ShelfZone[]>(`${branch(o, b)}/shelf-zones`, signal ? { signal } : {}),
  createZone: (
    o: string,
    b: string,
    body: { product_id: string; name: string; x0: string; y0: string; x1: string; y1: string },
  ) => apiPost<ShelfZone>(`${branch(o, b)}/shelf-zones`, body),
  retireZone: (o: string, b: string, zoneId: string) => apiPost<void>(`${branch(o, b)}/shelf-zones/${zoneId}/retire`),
  upload: (o: string, b: string, file: Blob) =>
    apiRequest<ShelfPhoto>('POST', `${branch(o, b)}/shelf-photos`, { rawBody: file }),
  photos: (o: string, b: string, signal?: AbortSignal) =>
    apiGet<ShelfPhoto[]>(`${branch(o, b)}/shelf-photos`, signal ? { signal } : {}),
  retry: (o: string, b: string, photoId: string) =>
    apiPost<ShelfPhoto>(`${branch(o, b)}/shelf-photos/${photoId}/retry`, {}),
  photo: (o: string, b: string, photoId: string, signal?: AbortSignal) =>
    apiGet<ShelfPhotoDetail>(`${branch(o, b)}/shelf-photos/${photoId}`, signal ? { signal } : {}),
  /** The private image needs the caller's token, so it is fetched (not an <img src>) and shown from a temporary URL. */
  image: (o: string, b: string, photoId: string, signal?: AbortSignal) =>
    apiRequest<Blob>('GET', `${branch(o, b)}/shelf-photos/${photoId}/image`, {
      asBlob: true,
      ...(signal ? { signal } : {}),
    }),
  accuracy: (o: string, b: string, signal?: AbortSignal) =>
    apiGet<VisionAccuracy>(`${branch(o, b)}/shelf-vision/accuracy`, signal ? { signal } : {}),
}

/** Scenario cases S1 to S5: code-computed findings, the Orchestrator's routing and trace, and the proposals. */
export const casesApi = {
  list: (o: string, filter: { branchId?: string; scenario?: string }, signal?: AbortSignal) =>
    apiGet<CaseSummary[]>(`${org(o)}/scenario-cases`, {
      params: {
        ...(filter.branchId ? { branch_id: filter.branchId } : {}),
        ...(filter.scenario ? { scenario: filter.scenario } : {}),
        limit: 100,
      },
      ...(signal ? { signal } : {}),
    }),
  get: (o: string, caseId: string, signal?: AbortSignal) =>
    apiGet<CaseDetail>(`${org(o)}/scenario-cases/${caseId}`, signal ? { signal } : {}),
  start: (o: string, caseId: string) => apiPost<CaseSummary>(`${org(o)}/scenario-cases/${caseId}/start`),
}

export const kpiApi = {
  get: (o: string, signal?: AbortSignal) => apiGet<AgentKpis>(`${org(o)}/agent-kpis`, signal ? { signal } : {}),
}

export interface ExecutionResult {
  id: string
  status: 'succeeded' | 'failed'
  result_type: string | null
  result_id: string | null
  error_code: string | null
  attempt: number
}

/** Carry out an APPROVED proposal. The server runs it as the caller, with the caller's own rights, once. */
export const executeProposal = (o: string, proposalId: string, parameters: Record<string, unknown>) =>
  apiPost<ExecutionResult>(`${org(o)}/agent-proposals/${proposalId}/execute`, { parameters })

export const proposalExecutions = (o: string, proposalId: string, signal?: AbortSignal) =>
  apiGet<ExecutionResult[]>(`${org(o)}/agent-proposals/${proposalId}/executions`, signal ? { signal } : {})
