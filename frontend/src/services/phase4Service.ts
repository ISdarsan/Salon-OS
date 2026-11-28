import type {
  Appointment,
  AppointmentCreateBody,
  AppointmentHistory,
  Attendance,
  Availability,
  Branch,
  Customer,
  InternalNote,
  LeaveRequest,
  LeaveType,
  MyStaff,
  NotificationPage,
  Page,
  ScheduleOverride,
  ScheduleWriteBody,
  StaffSchedule,
  Stylist,
} from '@/types/api'
import { apiGet, apiPatch, apiPost, apiPut } from './apiClient'

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}`
type Params = Record<string, string | number | string[] | undefined>
const opts = (params?: Params, signal?: AbortSignal) => ({
  ...(params ? { params } : {}),
  ...(signal ? { signal } : {}),
})

// --------------------------------------------------------------------------- appointments
export const appointmentApi = {
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Appointment>>(`${base(org)}/appointments`, opts(params, signal)),
  create: (org: string, body: AppointmentCreateBody) => apiPost<Appointment>(`${base(org)}/appointments`, body),
  walkIn: (org: string, body: unknown) => apiPost<Appointment>(`${base(org)}/walk-ins`, body),
  request: (org: string, body: unknown) => apiPost<Appointment>(`${base(org)}/booking-requests`, body),
  confirm: (org: string, id: string, body: { staff_id?: string | null; override_schedule?: boolean }) =>
    apiPost<Appointment>(`${base(org)}/appointments/${id}/confirm`, body),
  reject: (org: string, id: string, reason: string) =>
    apiPost<Appointment>(`${base(org)}/appointments/${id}/reject`, { reason }),
  cancel: (org: string, id: string, reason: string | null) =>
    apiPost<Appointment>(`${base(org)}/appointments/${id}/cancel`, { reason }),
  status: (org: string, id: string, status: 'IN_PROGRESS' | 'COMPLETED' | 'NO_SHOW', reason?: string) =>
    apiPost<Appointment>(`${base(org)}/appointments/${id}/status`, { status, reason: reason ?? null }),
  reschedule: (
    org: string,
    id: string,
    body: { starts_at: string; staff_id?: string | null; reason?: string | null; override_schedule?: boolean },
  ) => apiPost<Appointment>(`${base(org)}/appointments/${id}/reschedule`, body),
  assign: (org: string, id: string, staffId: string | null, override = false) =>
    apiPost<Appointment>(`${base(org)}/appointments/${id}/assign`, { staff_id: staffId, override_schedule: override }),
  changeRequest: (
    org: string,
    id: string,
    body: { kind: 'reschedule' | 'cancel'; message: string; preferred_starts_at?: string },
  ) => apiPost<Appointment>(`${base(org)}/appointments/${id}/change-request`, body),
  history: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<AppointmentHistory[]>(`${base(org)}/appointments/${id}/history`, signal ? { signal } : undefined),
  notes: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<InternalNote[]>(`${base(org)}/appointments/${id}/notes`, signal ? { signal } : undefined),
  addNote: (org: string, id: string, body: string) =>
    apiPost<InternalNote[]>(`${base(org)}/appointments/${id}/notes`, { body }),
  availability: (org: string, branchId: string, params: Params, signal?: AbortSignal) =>
    apiGet<Availability>(`${base(org)}/branches/${branchId}/availability`, opts(params, signal)),
  stylists: (org: string, branchId: string, signal?: AbortSignal) =>
    apiGet<Stylist[]>(`${base(org)}/branches/${branchId}/stylists`, signal ? { signal } : undefined),
}

export const customerApi = {
  search: (org: string, q: string, signal?: AbortSignal) =>
    apiGet<Page<Customer>>(`${base(org)}/customers`, opts({ q, limit: 10 }, signal)),
  create: (org: string, body: { full_name: string; phone?: string | null }) =>
    apiPost<Customer>(`${base(org)}/customers`, body),
}

// --------------------------------------------------------------------------- schedules
export const scheduleApi = {
  overview: (org: string, branchId: string, signal?: AbortSignal) =>
    apiGet<StaffSchedule[]>(`${base(org)}/branches/${branchId}/schedules`, signal ? { signal } : undefined),
  save: (org: string, staffId: string, body: ScheduleWriteBody) =>
    apiPut<StaffSchedule>(`${base(org)}/staff/${staffId}/schedule`, body),
  addOverride: (
    org: string,
    staffId: string,
    body: {
      branch_id: string
      on_date: string
      kind: 'day_off' | 'custom_hours'
      start_time?: string
      end_time?: string
      reason?: string
    },
  ) => apiPost<ScheduleOverride>(`${base(org)}/staff/${staffId}/schedule-overrides`, body),
  cancelOverride: (org: string, id: string) =>
    apiPost<ScheduleOverride>(`${base(org)}/schedule-overrides/${id}/cancel`, {}),
  setTimezone: (org: string, branchId: string, timezone: string | null) =>
    apiPatch<Branch>(`${base(org)}/branches/${branchId}/settings`, { timezone }),
}

// --------------------------------------------------------------------------- attendance
export const attendanceApi = {
  me: (org: string, signal?: AbortSignal) => apiGet<MyStaff>(`${base(org)}/me/staff`, signal ? { signal } : undefined),
  open: (org: string, signal?: AbortSignal) =>
    apiGet<Attendance | null>(`${base(org)}/attendance/open`, signal ? { signal } : undefined),
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Attendance>>(`${base(org)}/attendance`, opts(params, signal)),
  punchIn: (org: string, branchId: string) =>
    apiPost<Attendance>(`${base(org)}/attendance/punch-in`, { branch_id: branchId }),
  punchOut: (org: string, branchId: string) =>
    apiPost<Attendance>(`${base(org)}/attendance/punch-out`, { branch_id: branchId }),
  correct: (org: string, id: string, body: { reason: string; status?: string; clear_punch_out?: boolean }) =>
    apiPatch<Attendance>(`${base(org)}/attendance/${id}`, body),
  record: (
    org: string,
    body: { staff_id: string; branch_id: string; attendance_date: string; status: string; reason: string },
  ) => apiPost<Attendance>(`${base(org)}/attendance`, body),
}

export interface TodaySummary {
  date: string
  timezone: string
  counts: {
    scheduled: number
    present: number
    approved_leave: number
    not_marked_yet: number
  }
  people: Array<{
    branch_id: string
    branch_name: string
    staff_id: string
    name: string
    state: 'present' | 'approved_leave' | 'not_marked_yet'
    scheduled: boolean
    present: boolean
    approved_leave: boolean
  }>
}

export const todayApi = {
  list: (org: string, branchId: string | undefined, signal?: AbortSignal) =>
    apiGet<TodaySummary>(
      `${base(org)}/today`,
      opts(branchId ? { branch_id: branchId } : {}, signal),
    ),
}

// --------------------------------------------------------------------------- leave and notifications
export const leaveApi = {
  types: (org: string, signal?: AbortSignal) =>
    apiGet<LeaveType[]>(`${base(org)}/leave-types`, signal ? { signal } : undefined),
  createType: (org: string, body: { name: string; requires_attachment: boolean; is_paid?: boolean }) =>
    apiPost<LeaveType>(`${base(org)}/leave-types`, body),
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<LeaveRequest>>(`${base(org)}/leave-requests`, opts(params, signal)),
  submit: (
    org: string,
    body: {
      leave_type_id: string
      start_date: string
      end_date: string
      reason?: string | null
      attachment_reference?: string | null
    },
  ) => apiPost<LeaveRequest>(`${base(org)}/leave-requests`, body),
  decide: (org: string, id: string, decision: 'APPROVED' | 'REJECTED', comment: string | null) =>
    apiPost<LeaveRequest>(`${base(org)}/leave-requests/${id}/decision`, { decision, comment }),
  cancel: (org: string, id: string) => apiPost<LeaveRequest>(`${base(org)}/leave-requests/${id}/cancel`, {}),
}

export const notificationApi = {
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<NotificationPage>(`${base(org)}/notifications`, opts(params, signal)),
  read: (org: string, id: string) => apiPost<unknown>(`${base(org)}/notifications/${id}/read`, {}),
}
