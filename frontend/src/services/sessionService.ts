import type { Branch, Me, Page } from '@/types/api'
import { apiGet, apiPatch, apiPost, apiPut } from './apiClient'

export function fetchMe(signal?: AbortSignal): Promise<Me> {
  return apiGet<Me>('/api/v1/me', signal ? { signal } : undefined)
}

/** Branches the caller may see in an organization (the backend filters by role and branch). */
export function fetchBranches(organizationId: string, signal?: AbortSignal): Promise<Page<Branch>> {
  return apiGet<Page<Branch>>(`/api/v1/organizations/${organizationId}/branches`, {
    params: { limit: 200 },
    ...(signal ? { signal } : {}),
  })
}

export function createBranch(organizationId: string, body: {
  name: string
  branch_code: string
  address?: string
  city?: string
  state?: string
  country?: string
  timezone?: string
}): Promise<Branch> {
  return apiPost<Branch>(`/api/v1/organizations/${organizationId}/branches`, body)
}

export function updateBranch(
  organizationId: string,
  branchId: string,
  body: Partial<Pick<Branch, 'name' | 'branch_code' | 'address' | 'city' | 'state' | 'country' | 'status' | 'timezone'>>
): Promise<Branch> {
  return apiPatch<Branch>(`/api/v1/organizations/${organizationId}/branches/${branchId}`, body)
}

export function getBusinessHours(organizationId: string, branchId: string) {
  return apiGet<{ configured: boolean; timezone: string | null; days: Array<{ weekday: number; is_open: boolean; opens_at: string | null; closes_at: string | null }> }>(
    `/api/v1/organizations/${organizationId}/branches/${branchId}/business-hours`,
  )
}

export function setBusinessHours(
  organizationId: string,
  branchId: string,
  days: Array<{ weekday: number; is_open: boolean; opens_at: string | null; closes_at: string | null }>,
) {
  return apiPut<{ configured: boolean; timezone: string | null; days: typeof days }>(
    `/api/v1/organizations/${organizationId}/branches/${branchId}/business-hours`,
    { days },
  )
}

export function getBranchReadiness(organizationId: string, branchId: string) {
  return apiGet<{ ready_for_public_booking: boolean; checks: Array<{ code: string; ok: boolean; detail: string }> }>(
    `/api/v1/organizations/${organizationId}/branches/${branchId}/readiness`,
  )
}

export function listClosures(organizationId: string, branchId: string) {
  return apiGet<Array<{ id: string; starts_on: string; ends_on: string; kind: string; reason: string; status: string }>>(
    `/api/v1/organizations/${organizationId}/branches/${branchId}/closures`,
  )
}

export function createClosure(
  organizationId: string,
  branchId: string,
  body: { starts_on: string; ends_on: string; kind: 'holiday' | 'closure'; reason: string },
) {
  return apiPost<{ id: string; starts_on: string; ends_on: string; kind: string; reason: string; status: string }>(
    `/api/v1/organizations/${organizationId}/branches/${branchId}/closures`,
    body,
  )
}
