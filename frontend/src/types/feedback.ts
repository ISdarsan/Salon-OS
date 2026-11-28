/** Phase 9 (complaints and reviews) API types. Mirrors the backend schemas; the server decides every request. */

export type ComplaintStatus =
  | 'SUBMITTED'
  | 'UNDER_REVIEW'
  | 'ASSIGNED'
  | 'IN_PROGRESS'
  | 'WAITING_FOR_CUSTOMER'
  | 'RESOLVED'
  | 'REJECTED'
  | 'REOPENED'
  | 'CLOSED'
export type Priority = 'low' | 'normal' | 'high' | 'urgent'
export type ReviewStatus = 'PENDING' | 'PUBLISHED' | 'HIDDEN' | 'FLAGGED' | 'REJECTED'

export const COMPLAINT_STATUSES: readonly ComplaintStatus[] = [
  'SUBMITTED',
  'UNDER_REVIEW',
  'ASSIGNED',
  'IN_PROGRESS',
  'WAITING_FOR_CUSTOMER',
  'RESOLVED',
  'REJECTED',
  'REOPENED',
  'CLOSED',
]
export const PRIORITIES: readonly Priority[] = ['low', 'normal', 'high', 'urgent']
export const REVIEW_STATUSES: readonly ReviewStatus[] = ['PENDING', 'PUBLISHED', 'HIDDEN', 'FLAGGED', 'REJECTED']

/** The moves the server allows (it enforces them; the screen only offers the valid ones). */
export const NEXT_STATUSES: Record<ComplaintStatus, readonly ComplaintStatus[]> = {
  SUBMITTED: ['UNDER_REVIEW', 'WAITING_FOR_CUSTOMER', 'RESOLVED', 'REJECTED'],
  UNDER_REVIEW: ['IN_PROGRESS', 'WAITING_FOR_CUSTOMER', 'RESOLVED', 'REJECTED'],
  ASSIGNED: ['UNDER_REVIEW', 'IN_PROGRESS', 'WAITING_FOR_CUSTOMER', 'RESOLVED', 'REJECTED'],
  IN_PROGRESS: ['UNDER_REVIEW', 'WAITING_FOR_CUSTOMER', 'RESOLVED', 'REJECTED'],
  WAITING_FOR_CUSTOMER: ['UNDER_REVIEW', 'IN_PROGRESS', 'RESOLVED', 'REJECTED'],
  RESOLVED: ['CLOSED', 'REOPENED'],
  REJECTED: ['CLOSED', 'REOPENED'],
  REOPENED: ['UNDER_REVIEW', 'IN_PROGRESS', 'WAITING_FOR_CUSTOMER', 'RESOLVED', 'REJECTED'],
  CLOSED: [],
}

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface ComplaintCategory {
  id: string
  name: string
  description: string | null
  is_active: boolean
}

export interface ComplaintMessage {
  id: string
  visibility: 'customer' | 'internal'
  author_role: 'customer' | 'staff'
  author_name: string | null
  mine: boolean
  body: string
  created_at: string
}

export interface ComplaintHistory {
  from_status: string | null
  to_status: string
  actor_name: string | null
  reason: string | null
  created_at: string
}

/** What a customer sees of their own complaint: no priority, assignee, due date or internal notes. */
export interface PortalComplaint {
  id: string
  branch_name: string
  category_name: string
  subject: string
  description: string
  status: ComplaintStatus
  submitted_at: string
  resolved_at: string | null
  resolution_notes: string | null
  appointment_id: string | null
  service_name: string | null
  can_reply: boolean
  can_reopen: boolean
  reopen_until: string | null
  messages: ComplaintMessage[]
}

export interface PortalComplaintCreate {
  category_id: string
  subject: string
  description: string
  branch_id?: string | null
  appointment_id?: string | null
}

export interface Complaint {
  id: string
  branch_id: string
  branch_name: string
  customer_id: string
  customer_name: string | null
  appointment_id: string | null
  service_id: string | null
  service_name: string | null
  assigned_staff_id: string | null
  assigned_staff_name: string | null
  category_id: string
  category_name: string
  review_id: string | null
  subject: string
  priority: Priority
  status: ComplaintStatus
  submitted_via: 'customer' | 'staff'
  due_at: string | null
  submitted_at: string
  assigned_at: string | null
  resolved_at: string | null
  reopen_count: number
}

export interface ComplaintDetail extends Complaint {
  description: string
  resolution_notes: string | null
  messages: ComplaintMessage[]
  history: ComplaintHistory[]
  can_manage: boolean
  can_resolve: boolean
  can_note: boolean
}

export interface ComplaintSummary {
  by_status: Record<string, number>
  by_priority: Record<string, number>
  open_total: number
  unassigned: number
  overdue: number
}

export interface ComplaintLog {
  customer_id: string
  branch_id: string
  category_id: string
  subject: string
  description: string
  priority?: Priority
}

export interface ReviewResponse {
  id: string
  author_name: string | null
  body: string
  created_at: string
}

export interface ReviewHistory {
  from_status: string | null
  to_status: string
  actor_name: string | null
  reason: string | null
  created_at: string
}

export interface PortalReview {
  id: string
  appointment_id: string
  branch_name: string
  service_name: string | null
  staff_name: string | null
  rating: number
  feedback: string | null
  original_rating: number
  original_feedback: string | null
  created_at: string
  edited_at: string | null
  withdrawn: boolean
  can_edit: boolean
  edit_until: string | null
  responses: { body: string; created_at: string }[]
}

export interface EligibleAppointment {
  appointment_id: string
  branch_id: string
  branch_name: string
  starts_at: string
  services: string[]
  staff_name: string | null
}

/** The same external review link for every customer; it never depends on a rating. */
export interface ReviewLink {
  url: string | null
  branch_id: string | null
}

export interface Review {
  id: string
  branch_id: string
  branch_name: string
  customer_name: string | null
  appointment_id: string
  service_id: string | null
  service_name: string | null
  staff_id: string | null
  staff_name: string | null
  rating: number
  feedback: string | null
  original_rating: number
  original_feedback: string | null
  status: ReviewStatus
  low_rating: boolean
  edited_at: string | null
  withdrawn_at: string | null
  created_at: string
  responses: ReviewResponse[]
  history: ReviewHistory[]
  can_moderate: boolean
  can_respond: boolean
}

export interface BranchLink {
  branch_id: string
  branch_name: string
  public_review_url: string | null
}

export interface FeedbackSettings {
  public_review_url: string | null
  complaint_reopen_days: number
  branches: BranchLink[]
}
