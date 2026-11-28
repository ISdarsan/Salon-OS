import type {
  OtpIssued,
  PublicBookingCreated,
  PublicBookingView,
  PublicBranch,
  PublicReviewDone,
  PublicReviewView,
  PublicService,
  PublicSlots,
  PublicStylist,
} from '@/types/public'
import { apiGet, apiPost } from './apiClient'

const open = { authenticated: false }
const salon = (slug: string) => `/api/v1/public/${encodeURIComponent(slug)}`
const sig = (signal?: AbortSignal) => (signal ? { signal } : {})

/** Calls that work without signing in. Nothing here sends or receives a customer's history. */
export const publicApi = {
  branches: (slug: string, signal?: AbortSignal) =>
    apiGet<PublicBranch[]>(`${salon(slug)}/branches`, { ...open, ...sig(signal) }),
  services: (slug: string, branch: string, signal?: AbortSignal) =>
    apiGet<PublicService[]>(`${salon(slug)}/branches/${branch}/services`, { ...open, ...sig(signal) }),
  stylists: (slug: string, branch: string, signal?: AbortSignal) =>
    apiGet<PublicStylist[]>(`${salon(slug)}/branches/${branch}/stylists`, { ...open, ...sig(signal) }),
  slots: (slug: string, branch: string, date: string, services: string[], stylistId?: string, signal?: AbortSignal) =>
    apiGet<PublicSlots>(`${salon(slug)}/branches/${branch}/slots`, {
      ...open,
      params: { date, service: services, ...(stylistId ? { stylist_id: stylistId } : {}) },
      ...sig(signal),
    }),
  requestCode: (slug: string, phone: string) => apiPost<OtpIssued>(`${salon(slug)}/otp/request`, { phone }, open),
  verifyCode: (slug: string, body: { phone: string; verification_id: string; code: string }) =>
    apiPost<{ verified: boolean; verification_id: string }>(`${salon(slug)}/otp/verify`, body, open),
  book: (
    slug: string,
    body: {
      branch_id: string
      services: { service_id: string; variant_id: string | null }[]
      starts_at: string
      stylist_id: string | null
      name: string
      phone: string
      verification_id: string
      note: string | null
    },
  ) => apiPost<PublicBookingCreated>(`${salon(slug)}/bookings`, body, open),
  view: (token: string, signal?: AbortSignal) =>
    apiGet<PublicBookingView>(`/api/v1/booking-links/${encodeURIComponent(token)}`, { ...open, ...sig(signal) }),
  cancel: (token: string) =>
    apiPost<{ ok: boolean }>(`/api/v1/booking-links/${encodeURIComponent(token)}/cancel`, undefined, open),
  changeRequest: (token: string, body: { message: string; preferred_starts_at?: string }) =>
    apiPost<{ ok: boolean }>(`/api/v1/booking-links/${encodeURIComponent(token)}/change-request`, body, open),
  review: (token: string, signal?: AbortSignal) =>
    apiGet<PublicReviewView>(`/api/v1/review-links/${encodeURIComponent(token)}`, { ...open, ...sig(signal) }),
  submitReview: (token: string, body: { rating: number; feedback: string | null }) =>
    apiPost<PublicReviewDone>(`/api/v1/review-links/${encodeURIComponent(token)}`, body, open),
}
