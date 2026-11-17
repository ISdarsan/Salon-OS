import type { Page } from '@/types/api'
import type {
  ConsentVersionItem,
  LinkRequestItem,
  PortalAppointment,
  PortalAvailability,
  PortalBranch,
  PortalCatalogue,
  PortalConsent,
  PortalMe,
  PortalProfile,
  PortalSettings,
  PortalStylist,
  PrivacyRequestItem,
} from '@/types/portal'
import { apiGet, apiPatch, apiPost, apiPut } from './apiClient'

const base = (org: string) => `/api/v1/organizations/${org}`
const sig = (signal?: AbortSignal) => (signal ? { signal } : undefined)

/** Customer-facing calls. The server derives "who am I" from the sign-in; ids sent here are never trusted for ownership. */
export const portalApi = {
  enroll: (organizationSlug: string) =>
    apiPost<{ organization_id: string }>('/api/v1/portal/enroll', { organization_slug: organizationSlug }),
  me: (org: string, signal?: AbortSignal) => apiGet<PortalMe>(`${base(org)}/portal/me`, sig(signal)),
  profile: (org: string, signal?: AbortSignal) => apiGet<PortalProfile>(`${base(org)}/portal/profile`, sig(signal)),
  updateProfile: (org: string, body: { full_name: string; phone: string | null }) =>
    apiPatch<PortalProfile>(`${base(org)}/portal/profile`, body),
  branches: (org: string, signal?: AbortSignal) => apiGet<PortalBranch[]>(`${base(org)}/portal/branches`, sig(signal)),
  stylists: (org: string, branchId: string, signal?: AbortSignal) =>
    apiGet<PortalStylist[]>(`${base(org)}/portal/branches/${branchId}/stylists`, sig(signal)),
  catalogue: (org: string, branchId: string | undefined, signal?: AbortSignal) =>
    apiGet<PortalCatalogue>(`${base(org)}/portal/catalogue`, {
      ...(branchId ? { params: { branch_id: branchId } } : {}),
      ...(signal ? { signal } : {}),
    }),
  availability: (
    org: string,
    params: { branch_id: string; date: string; services: string[]; staff_id?: string },
    signal?: AbortSignal,
  ) => apiGet<PortalAvailability>(`${base(org)}/portal/availability`, { params, ...(signal ? { signal } : {}) }),
  book: (
    org: string,
    body: {
      branch_id: string
      services: { service_id: string; variant_id: string | null }[]
      starts_at: string
      requested_staff_id?: string
      customer_note?: string
    },
  ) => apiPost<PortalAppointment>(`${base(org)}/portal/bookings`, body),
  appointments: (org: string, scope: 'upcoming' | 'history', signal?: AbortSignal) =>
    apiGet<Page<PortalAppointment>>(`${base(org)}/portal/appointments`, {
      params: { scope, limit: 100 },
      ...(signal ? { signal } : {}),
    }),
  withdraw: (org: string, id: string) =>
    apiPost<PortalAppointment>(`${base(org)}/portal/appointments/${id}/withdraw`, {}),
  requestChange: (
    org: string,
    id: string,
    body: { kind: 'reschedule' | 'cancel'; message: string; preferred_starts_at?: string },
  ) => apiPost<PortalAppointment>(`${base(org)}/portal/appointments/${id}/change-requests`, body),
  consents: (org: string, signal?: AbortSignal) => apiGet<PortalConsent[]>(`${base(org)}/portal/consents`, sig(signal)),
  recordConsent: (org: string, versionId: string, decision: 'granted' | 'withdrawn') =>
    apiPost<PortalConsent[]>(`${base(org)}/portal/consents`, { version_id: versionId, decision }),
  privacyRequests: (org: string, signal?: AbortSignal) =>
    apiGet<PrivacyRequestItem[]>(`${base(org)}/portal/privacy-requests`, sig(signal)),
  createPrivacyRequest: (org: string, kind: 'access' | 'deletion', note: string | null) =>
    apiPost<PrivacyRequestItem>(`${base(org)}/portal/privacy-requests`, { kind, ...(note ? { note } : {}) }),
  cancelPrivacyRequest: (org: string, id: string) =>
    apiPost<PrivacyRequestItem>(`${base(org)}/portal/privacy-requests/${id}/cancel`, {}),
  myData: (org: string) => apiGet<unknown>(`${base(org)}/portal/my-data`),
}

/** Staff-side administration of the portal. */
export const portalAdminApi = {
  settings: (org: string, signal?: AbortSignal) =>
    apiGet<PortalSettings>(`${base(org)}/portal-admin/settings`, sig(signal)),
  saveSettings: (org: string, body: PortalSettings) =>
    apiPut<PortalSettings>(`${base(org)}/portal-admin/settings`, body),
  linkRequests: (org: string, signal?: AbortSignal) =>
    apiGet<LinkRequestItem[]>(`${base(org)}/portal-admin/link-requests`, {
      params: { status: 'pending' },
      ...(signal ? { signal } : {}),
    }),
  decideLink: (org: string, id: string, body: { approve: boolean; customer_id?: string; note?: string }) =>
    apiPost<void>(`${base(org)}/portal-admin/link-requests/${id}/decision`, body),
  versions: (org: string, signal?: AbortSignal) =>
    apiGet<ConsentVersionItem[]>(`${base(org)}/portal-admin/consent-versions`, sig(signal)),
  createVersion: (org: string, body: { purpose: string; title: string; body: string }) =>
    apiPost<ConsentVersionItem>(`${base(org)}/portal-admin/consent-versions`, body),
  publishVersion: (org: string, id: string) =>
    apiPost<ConsentVersionItem>(`${base(org)}/portal-admin/consent-versions/${id}/publish`, {}),
  retireVersion: (org: string, id: string) =>
    apiPost<ConsentVersionItem>(`${base(org)}/portal-admin/consent-versions/${id}/retire`, {}),
  privacyRequests: (org: string, signal?: AbortSignal) =>
    apiGet<PrivacyRequestItem[]>(`${base(org)}/portal-admin/privacy-requests`, sig(signal)),
  decidePrivacy: (org: string, id: string, status: string, note: string | null) =>
    apiPost<PrivacyRequestItem>(`${base(org)}/portal-admin/privacy-requests/${id}/decision`, {
      status,
      ...(note ? { note } : {}),
    }),
}
