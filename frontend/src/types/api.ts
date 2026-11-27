/** Shapes returned by the SalonOS backend (kept in step with backend/app/schemas). */

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface Profile {
  id: string
  full_name: string | null
  email: string | null
}

export interface Organization {
  id: string
  name: string
  slug: string
  status: string
}

/** One grant. branch_id is null for organization-wide access. */
export interface Membership {
  organization_id: string
  branch_id: string | null
  role_key: string
  permissions: string[]
}

export interface Me {
  profile: Profile
  organizations: Organization[]
  memberships: Membership[]
}

export interface Branch {
  id: string
  organization_id: string
  name: string
  branch_code: string
  address: string | null
  city: string | null
  state: string | null
  country: string | null
  status: string
  /** IANA zone (for example "Asia/Kolkata"); null until the owner sets it. */
  timezone?: string | null
  created_at: string
  updated_at: string
}

// --------------------------------------------------------------------------- Phase 3: catalogue, staff, products, mapping
export type ServiceStatus = 'draft' | 'active' | 'inactive' | 'archived'
export type Audience = 'all' | 'women' | 'men'
export type VariantType = 'standard' | 'hair_length' | 'area' | 'quantity' | 'other'
export type Unit = 'g' | 'ml' | 'piece' | 'kit'
export type QuantityMode = 'fixed' | 'range' | 'actual' | 'excluded'

export interface ServiceCategory {
  id: string
  name: string
  sort_order: number
  status: string
}

/** Money arrives as decimal strings (never floats). null = not yet known. */
export interface ServiceVariant {
  id: string
  service_id: string
  label: string | null
  variant_type: VariantType
  sort_order: number
  regular_price: string | null
  member_price: string | null
  member_available: boolean
  is_starting_price: boolean
  duration_minutes: number | null
  status: ServiceStatus
}

export interface Service {
  id: string
  organization_id: string
  category_id: string | null
  name: string
  audience: Audience
  description: string | null
  duration_minutes: number | null
  buffer_minutes: number
  is_best_seller: boolean
  status: ServiceStatus
  source: string
  source_reference: string | null
  variants: ServiceVariant[]
  missing_price: boolean
  missing_duration: boolean
}

export interface VariantInput {
  label: string | null
  variant_type: VariantType
  sort_order: number
  regular_price: string | null
  member_price: string | null
  member_available: boolean
  is_starting_price: boolean
  duration_minutes: number | null
}

export interface ServiceCreateBody {
  name: string
  category_id: string | null
  audience: Audience
  description?: string | null
  duration_minutes: number | null
  is_best_seller: boolean
  status: ServiceStatus
  variants: VariantInput[]
}

export interface StaffDesignation {
  id: string
  name: string
  sort_order: number
  status: string
}

export interface StaffMember {
  id: string
  full_name: string
  display_name: string | null
  designation_id: string | null
  user_profile_id: string | null
  phone: string | null
  email: string | null
  joined_on: string | null
  status: string
  branch_ids: string[]
  primary_branch_id: string | null
  service_ids: string[]
}

export interface Product {
  id: string
  name: string
  brand: string | null
  product_line: string | null
  kind: 'consumable' | 'retail'
  base_unit: Unit
  pack_size: string | null
  sku: string | null
  barcode: string | null
  shade_code: string | null
  status: ServiceStatus
  source: string
}

export interface ProductGroup {
  id: string
  name: string
  description: string | null
  base_unit: Unit
  status: ServiceStatus
  product_ids: string[]
}

export interface MappingLine {
  id: string
  branch_id: string | null
  service_id: string
  variant_id: string | null
  product_id: string | null
  product_group_id: string | null
  quantity_mode: QuantityMode
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  unit: Unit | null
  effective_from: string
  effective_to: string | null
  status: 'draft' | 'active' | 'archived'
  source: string
  source_text: string | null
  notes: string | null
  approved_at: string | null
}

export interface MappingCreateBody {
  service_id: string
  variant_id: string | null
  branch_id: string | null
  product_id: string | null
  product_group_id: string | null
  quantity_mode: QuantityMode
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  effective_from: string | null
  effective_to: string | null
  notes: string | null
}

export interface ResolvedComponent {
  line_id: string
  product_id: string | null
  product_group_id: string | null
  quantity_mode: QuantityMode
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  unit: Unit | null
  scope: 'branch' | 'organization'
  variant_specific: boolean
  needs_entry: boolean
}

export interface EffectiveMapping {
  service_id: string
  branch_id: string | null
  variant_id: string | null
  on: string
  components: ResolvedComponent[]
}

// --------------------------------------------------------------------------- Phase 4: scheduling and workforce
export type AppointmentStatus = 'PENDING' | 'CONFIRMED' | 'IN_PROGRESS' | 'COMPLETED' | 'CANCELLED' | 'NO_SHOW'
export type ServiceState = 'awaiting_confirmation' | 'scheduled' | 'waiting' | 'in_service' | 'done' | 'closed'

export interface PersonBrief {
  id: string
  name: string
}

export interface AppointmentLine {
  service_id: string
  variant_id: string | null
  name: string
  variant_label: string | null
  duration_minutes: number | null
}

export interface Appointment {
  id: string
  branch_id: string
  status: AppointmentStatus
  source: 'internal' | 'customer' | 'walk_in'
  starts_at: string
  ends_at: string | null
  needs_manual_scheduling: boolean
  arrival_at: string | null
  started_at: string | null
  completed_at: string | null
  customer: { id: string; full_name: string; phone: string | null } | null
  staff: PersonBrief | null
  requested_staff: PersonBrief | null
  services: AppointmentLine[]
  customer_note: string | null
  cancelled_reason: string | null
  service_state: ServiceState
  timezone: string | null
  created_at: string
}

export interface AppointmentCreateBody {
  branch_id: string
  customer_id: string
  services: { service_id: string; variant_id?: string | null }[]
  starts_at: string
  ends_at?: string | null
  staff_id?: string | null
  requested_staff_id?: string | null
  customer_note?: string | null
  internal_note?: string | null
  confirm?: boolean
  override_schedule?: boolean
}

export interface AppointmentHistory {
  id: string
  event_type: string
  from_status: string | null
  to_status: string | null
  from_starts_at: string | null
  to_starts_at: string | null
  reason: string | null
  changed_by: string | null
  created_at: string
}

export interface InternalNote {
  id: string
  body: string
  created_by: string | null
  created_at: string
}

export interface Customer {
  id: string
  full_name: string
  phone: string | null
  email: string | null
  notes: string | null
  status: string
}

export interface Stylist {
  id: string
  name: string
  designation: string | null
}

export interface CandidateAvailability {
  staff_id: string
  name: string
  status: 'available' | 'unavailable' | 'unverified'
  reasons: string[]
  requires_manual_scheduling: boolean
  skill_match: boolean | null
}

export interface Availability {
  branch_id: string
  starts_at: string
  ends_at: string | null
  duration_minutes: number | null
  duration_known: boolean
  timezone: string | null
  candidates: CandidateAvailability[]
}

export interface ScheduleRow {
  id: string
  staff_id: string
  branch_id: string
  weekday: number
  start_time: string
  end_time: string
  effective_from: string
  effective_to: string | null
  status: string
  breaks: { start_time: string; end_time: string }[]
}

export interface ScheduleOverride {
  id: string
  staff_id: string
  branch_id: string
  on_date: string
  kind: 'day_off' | 'custom_hours'
  start_time: string | null
  end_time: string | null
  reason: string | null
  status: string
}

export interface StaffSchedule {
  staff_id: string
  name: string
  schedule_configured: boolean
  rows: ScheduleRow[]
  overrides: ScheduleOverride[]
}

export interface ScheduleWriteBody {
  branch_id: string
  effective_from: string
  days: { weekday: number; start_time: string; end_time: string; breaks: { start_time: string; end_time: string }[] }[]
}

export type AttendanceStatus = 'PRESENT' | 'ABSENT' | 'LATE' | 'HALF_DAY' | 'ON_LEAVE' | 'PENDING_REVIEW'

export interface Attendance {
  id: string
  staff_id: string
  staff_name: string | null
  branch_id: string
  attendance_date: string
  punched_in_at: string | null
  punched_out_at: string | null
  status: AttendanceStatus
  source: string
  location_status: string
  notes: string | null
  timezone: string | null
  presence_verified: boolean
}

export interface LeaveType {
  id: string
  name: string
  requires_attachment: boolean
  /** Phase 8: approved leave of an unpaid type reduces salary. */
  is_paid?: boolean
  status: string
}

export type LeaveStatus = 'PENDING' | 'MANAGER_APPROVED' | 'APPROVED' | 'REJECTED' | 'CANCELLED'

export interface LeaveRequest {
  id: string
  staff_id: string
  staff_name: string | null
  leave_type_id: string
  leave_type_name: string | null
  start_date: string
  end_date: string
  reason: string | null
  attachment_reference: string | null
  status: LeaveStatus
  decided_by: string | null
  decided_at: string | null
  manager_comment: string | null
  created_at: string
  /** Two-step leave: the Manager's first approval, then HR or the Admin decides finally. */
  first_decided_by?: string | null
  first_decided_at?: string | null
  first_comment?: string | null
  /** Open bookings of this person inside the dates (null when not shown to this viewer). */
  booking_clashes?: number | null
}

export interface AppNotification {
  id: string
  kind: string
  title: string
  body: string | null
  resource_type: string | null
  resource_id: string | null
  read_at: string | null
  created_at: string
}

export interface NotificationPage extends Page<AppNotification> {
  unread: number
}

export interface MyStaff {
  id: string
  name: string
  branch_ids: string[]
}
