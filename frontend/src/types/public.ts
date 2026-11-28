/** Shapes of the anonymous booking, manage-booking and review APIs (no account, no tenant id: the salon is named by its slug). */
export interface PublicBranch {
  id: string
  name: string
  city: string | null
  address: string | null
  timezone: string
}

export interface PublicVariant {
  id: string
  label: string
  duration_minutes: number
  price: string | null
  price_is_starting: boolean
}

export interface PublicService {
  id: string
  name: string
  description: string | null
  duration_minutes: number | null
  variants: PublicVariant[]
}

export interface PublicStylist {
  id: string
  name: string
}

export interface PublicSlot {
  starts_at: string
  stylist_ids: string[]
}

export interface PublicSlots {
  branch_id: string
  date: string
  timezone: string
  duration_minutes: number
  slot_minutes: number
  slots: PublicSlot[]
}

export interface OtpIssued {
  verification_id: string
  expires_in_seconds: number
  resend_after_seconds: number
}

export interface PublicBookingCreated {
  status: string
  starts_at: string
  ends_at: string
  expires_at: string
  stylist_name: string | null
  manage_token: string
}

export interface PublicBookingView {
  status: string
  starts_at: string
  ends_at: string | null
  expires_at: string | null
  branch_name: string
  timezone: string | null
  stylist_name: string | null
  services: string[]
  can_cancel: boolean
}

export interface PublicReviewView {
  branch_name: string
  services: string[]
  stylist_name: string | null
  visit_date: string
  expires_at: string
  review_url: string | null
}

export interface PublicReviewDone {
  ok: boolean
  review_url: string | null
}
