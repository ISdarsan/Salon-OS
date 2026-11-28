import type {
  Complaint,
  ComplaintCategory,
  ComplaintDetail,
  ComplaintLog,
  ComplaintMessage,
  ComplaintStatus,
  ComplaintSummary,
  EligibleAppointment,
  FeedbackSettings,
  Page,
  PortalComplaint,
  PortalComplaintCreate,
  PortalReview,
  Priority,
  Review,
  ReviewLink,
  ReviewStatus,
} from '@/types/feedback'
import { apiGet, apiPatch, apiPost, apiPut } from './apiClient'

const base = (org: string) => `/api/v1/organizations/${org}`
type Params = Record<string, string | number | boolean | undefined>
const opts = (params?: Params, signal?: AbortSignal) => ({
  ...(params ? { params: clean(params) } : {}),
  ...(signal ? { signal } : {}),
})
function clean(params: Params): Record<string, string | number> {
  const out: Record<string, string | number> = {}
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === '') continue
    out[key] = typeof value === 'boolean' ? String(value) : value
  }
  return out
}

/** Complaints, reviews and feedback settings. Ownership and permissions are decided by the server, never by these ids. */
export const feedbackApi = {
  // ----- customer
  portalCategories: (org: string, signal?: AbortSignal) =>
    apiGet<ComplaintCategory[]>(`${base(org)}/portal/complaint-categories`, opts(undefined, signal)),
  myComplaints: (org: string, signal?: AbortSignal) =>
    apiGet<PortalComplaint[]>(`${base(org)}/portal/complaints`, opts(undefined, signal)),
  submitComplaint: (org: string, body: PortalComplaintCreate) =>
    apiPost<PortalComplaint>(`${base(org)}/portal/complaints`, body),
  replyToComplaint: (org: string, id: string, body: string) =>
    apiPost<PortalComplaint>(`${base(org)}/portal/complaints/${id}/messages`, { body }),
  reopenMyComplaint: (org: string, id: string, reason: string) =>
    apiPost<PortalComplaint>(`${base(org)}/portal/complaints/${id}/reopen`, { reason }),
  eligible: (org: string, signal?: AbortSignal) =>
    apiGet<EligibleAppointment[]>(`${base(org)}/portal/reviews/eligible`, opts(undefined, signal)),
  myReviews: (org: string, signal?: AbortSignal) =>
    apiGet<PortalReview[]>(`${base(org)}/portal/reviews`, opts(undefined, signal)),
  reviewLink: (org: string, branchId?: string, signal?: AbortSignal) =>
    apiGet<ReviewLink>(`${base(org)}/portal/review-link`, opts({ branch_id: branchId }, signal)),
  submitReview: (org: string, body: { appointment_id: string; rating: number; feedback?: string }) =>
    apiPost<PortalReview>(`${base(org)}/portal/reviews`, body),
  editReview: (org: string, id: string, body: { rating: number; feedback?: string }) =>
    apiPatch<PortalReview>(`${base(org)}/portal/reviews/${id}`, body),
  withdrawReview: (org: string, id: string) => apiPost<PortalReview>(`${base(org)}/portal/reviews/${id}/withdraw`, {}),

  // ----- complaints (staff and management)
  categories: (org: string, signal?: AbortSignal) =>
    apiGet<ComplaintCategory[]>(`${base(org)}/complaint-categories`, opts(undefined, signal)),
  createCategory: (org: string, body: { name: string; description?: string }) =>
    apiPost<ComplaintCategory>(`${base(org)}/complaint-categories`, body),
  updateCategory: (org: string, id: string, body: { name?: string; is_active?: boolean }) =>
    apiPatch<ComplaintCategory>(`${base(org)}/complaint-categories/${id}`, body),
  summary: (org: string, branchId?: string, signal?: AbortSignal) =>
    apiGet<ComplaintSummary>(`${base(org)}/complaints/summary`, opts({ branch_id: branchId }, signal)),
  complaints: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Complaint>>(`${base(org)}/complaints`, opts(params, signal)),
  complaint: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<ComplaintDetail>(`${base(org)}/complaints/${id}`, opts(undefined, signal)),
  logComplaint: (org: string, body: ComplaintLog) => apiPost<ComplaintDetail>(`${base(org)}/complaints`, body),
  updateComplaint: (
    org: string,
    id: string,
    body: { priority?: Priority; due_at?: string | null; clear_due_at?: boolean; category_id?: string },
  ) => apiPatch<ComplaintDetail>(`${base(org)}/complaints/${id}`, body),
  assign: (org: string, id: string, body: { staff_id: string; note?: string }) =>
    apiPost<ComplaintDetail>(`${base(org)}/complaints/${id}/assign`, body),
  changeStatus: (
    org: string,
    id: string,
    body: { to_status: ComplaintStatus; reason?: string; resolution_notes?: string },
  ) => apiPost<ComplaintDetail>(`${base(org)}/complaints/${id}/status`, body),
  addMessage: (org: string, id: string, body: { visibility: 'customer' | 'internal'; body: string }) =>
    apiPost<ComplaintMessage>(`${base(org)}/complaints/${id}/messages`, body),

  // ----- reviews (management and staff)
  reviews: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Review>>(`${base(org)}/reviews`, opts(params, signal)),
  review: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<Review>(`${base(org)}/reviews/${id}`, opts(undefined, signal)),
  moderate: (org: string, id: string, body: { to_status: ReviewStatus; reason?: string }) =>
    apiPost<Review>(`${base(org)}/reviews/${id}/moderate`, body),
  respond: (org: string, id: string, body: string) => apiPost<Review>(`${base(org)}/reviews/${id}/responses`, { body }),
  openComplaint: (org: string, id: string, body: { category_id: string; subject: string; description: string }) =>
    apiPost<ComplaintDetail>(`${base(org)}/reviews/${id}/complaint`, body),

  // ----- settings
  settings: (org: string, signal?: AbortSignal) =>
    apiGet<FeedbackSettings>(`${base(org)}/feedback-settings`, opts(undefined, signal)),
  saveSettings: (org: string, body: { public_review_url: string | null; complaint_reopen_days: number }) =>
    apiPut<FeedbackSettings>(`${base(org)}/feedback-settings`, body),
  saveBranchLink: (org: string, branchId: string, url: string | null) =>
    apiPut<FeedbackSettings>(`${base(org)}/feedback-settings/branches/${branchId}`, { public_review_url: url }),
}
