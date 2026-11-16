import type { Branch, Me, Page } from '@/types/api'
import { apiGet } from './apiClient'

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
