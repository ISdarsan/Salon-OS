/** Shapes returned by the customer-portal endpoints (Phase 5). Kept apart from the staff-facing types on purpose. */
import type { AppointmentStatus } from '@/types/api'

export interface PortalMe {
  state: 'linked' | 'link_pending' | 'unlinked'
  customer_name: string | null
  account_email: string | null
}

export interface PortalProfile {
  full_name: string
  phone: string | null
  contact_email: string | null
  account_email: string | null
}

export interface PortalVariant {
  id: string
  label: string | null
  variant_type: string
  sort_order: number
  /** Decimal string; null = the salon has not published a price. */
  price: string | null
  price_is_starting: boolean
  duration_minutes: number | null
}

export interface PortalServiceItem {
  id: string
  name: string
  description: string | null
  category_id: string | null
  audience: string
  duration_minutes: number | null
  variants: PortalVariant[]
}

export interface PortalCatalogue {
  categories: { id: string; name: string }[]
  services: PortalServiceItem[]
}

export interface PortalBranch {
  id: string
  name: string
  city: string | null
  address: string | null
  timezone: string | null
}

export interface PortalStylist {
  id: string
  name: string
}

export interface PortalAvailability {
  branch_id: string
  date: string
  timezone: string | null
  duration_minutes: number | null
  slot_minutes: number | null
  slots: { starts_at: string; stylist_ids: string[] }[]
  stylists: PortalStylist[]
  manual_review_required: boolean
  reasons: string[]
}

export interface PortalAppointment {
  id: string
  branch_id: string
  branch_name: string | null
  status: AppointmentStatus
  starts_at: string
  ends_at: string | null
  timezone: string | null
  services: string[]
  stylist_name: string | null
  preferred_stylist_name: string | null
  customer_note: string | null
  needs_manual_review: boolean
  can_withdraw: boolean
  can_request_change: boolean
  availability_verified: boolean | null
}

export interface PortalConsent {
  version_id: string
  purpose: string
  version: number
  title: string
  body: string
  my_decision: 'granted' | 'withdrawn' | null
  decided_at: string | null
}

export interface PrivacyRequestItem {
  id: string
  kind: 'access' | 'deletion'
  status: 'submitted' | 'in_review' | 'approved' | 'rejected' | 'fulfilled' | 'cancelled'
  customer_note: string | null
  decision_note: string | null
  created_at: string
  customer_name: string | null
  events: { from_status: string | null; to_status: string; note: string | null; created_at: string }[]
}

export interface PortalSettings {
  self_registration_enabled: boolean
  slot_minutes: number | null
}

export interface LinkRequestItem {
  id: string
  status: 'pending' | 'approved' | 'rejected'
  requester_name: string | null
  requester_email: string | null
  candidate_count: number
  candidates: { id: string; full_name: string; phone: string | null; email: string | null }[]
  created_at: string
  decision_note: string | null
}

export interface ConsentVersionItem {
  id: string
  purpose: string
  version: number
  title: string
  body: string
  status: 'draft' | 'published' | 'retired'
  published_at: string | null
}
