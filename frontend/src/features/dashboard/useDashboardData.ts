import { useMemo, useState } from 'react'
import { defaultPeriod } from '@/components/reports/periods'
import { geometry } from '@/components/reports/format'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useResource, type ResourceState } from '@/hooks/useResource'
import { addDays, dateKey, dayStart, deviceTimeZone } from '@/lib/datetime'
import { Perm } from '@/lib/permissions'
import { appointmentApi, attendanceApi, todayApi, type TodaySummary } from '@/services/phase4Service'
import { financeApi } from '@/services/financeService'
import { reportsApi } from '@/services/reportsService'
import type { Appointment, Attendance } from '@/types/api'
import type { ReportKey, ReportMetric, ReportPeriod, ReportResult } from '@/types/reports'

/** One week of net revenue (ex-GST) for the trend chart; `value` is geometry only, never a displayed number. */
export interface TrendPoint {
  from: string
  to: string
  value: number | null
  exact: string | null
}

export function metricOf(result: ReportResult | null, key: string): ReportMetric | null {
  return result?.metrics?.find((metric) => metric.key === key) ?? null
}

export const WEEKS = 6

function useReport(
  org: string,
  key: ReportKey,
  period: ReportPeriod,
  branch: string | undefined,
  enabled: boolean,
): ResourceState<ReportResult> {
  return useResource(
    (signal) => reportsApi.report(org, key, period, branch, signal),
    [org, key, period.from, period.to, period.compare, branch ?? ''],
    enabled && !!org,
  )
}

/**
 * Everything the owner and manager dashboards show, read from the existing report and schedule APIs only.
 * Each part is fetched only when this person holds the permission the server would check anyway.
 */
export function useDashboardData() {
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const { canAnywhere } = usePermissions()
  const org = current?.id ?? ''
  const branch = selectedBranchId ?? undefined

  const canFinance = canAnywhere(Perm.REPORT_FINANCIAL)
  const canOps = canAnywhere(Perm.REPORT_OPERATIONS)
  const canInventory = canAnywhere(Perm.INVENTORY_REPORT)
  const canStaff = canAnywhere(Perm.REPORT_STAFF)
  const canSchedule = canAnywhere(Perm.APPOINTMENT_READ)
  const canConfirm = canAnywhere(Perm.APPOINTMENT_CONFIRM)
  const canAttendance = canAnywhere(Perm.ATTENDANCE_READ)
  const canVerifyExpenses = canAnywhere(Perm.EXPENSE_VERIFY)
  const canPayAdvances = canAnywhere(Perm.ADVANCE_PAY)
  const canPayPayroll = canAnywhere(Perm.PAYROLL_PAY)
  // Plain Staff hold appointment.progress and attendance.punch only: the server returns just THEIR appointments
  // (row-level security) and their own punch record. They never get the branch-wide views.
  const canOwnDay = canAnywhere(Perm.APPOINTMENT_PROGRESS)
  const canPunch = canAnywhere(Perm.ATTENDANCE_PUNCH)
  const personal = !canSchedule && canOwnDay
  // The appointments list answers only to read, progress or request holders; confirm alone cannot call it.
  const canListAppointments = canSchedule || canOwnDay || canAnywhere(Perm.APPOINTMENT_REQUEST)
  const canPending = canConfirm && canListAppointments

  // Month so far, compared with the previous period of equal length.
  const month = useMemo(() => ({ ...defaultPeriod(), compare: true }), [])
  const [zone] = useState(deviceTimeZone)
  const [today] = useState(() => dateKey(new Date(), deviceTimeZone()))

  const finance = useReport(org, 'financial-summary', month, branch, canFinance)
  const appointmentsReport = useReport(org, 'appointments-summary', month, branch, canOps)
  const inventory = useReport(org, 'inventory-summary', month, branch, canInventory)
  const staff = useReport(org, 'staff-performance', month, branch, canStaff)

  const trend = useResource<TrendPoint[]>(
    async (signal) => {
      const weeks = Array.from({ length: WEEKS }, (_, i) => {
        const end = addDays(today, -7 * (WEEKS - 1 - i))
        return { from: addDays(end, -6), to: end }
      })
      const results = await Promise.all(
        weeks.map((week) => reportsApi.report(org, 'financial-summary', { ...week, compare: false }, branch, signal)),
      )
      return results.map((result, i) => {
        const metric = metricOf(result, 'net_revenue_ex_gst')
        return {
          from: weeks[i]!.from,
          to: weeks[i]!.to,
          value: metric?.value == null ? null : geometry(metric.value),
          exact: metric?.value ?? null,
        }
      })
    },
    [org, today, branch ?? ''],
    canFinance && !!org,
  )

  const todays = useResource<Appointment[]>(
    async (signal) => {
      const page = await appointmentApi.list(
        org,
        {
          from: dayStart(today, zone).toISOString(),
          to: dayStart(addDays(today, 1), zone).toISOString(),
          limit: 100,
          ...(branch ? { branch_id: branch } : {}),
        },
        signal,
      )
      return page.items
    },
    [org, today, branch ?? ''],
    (canSchedule || canOwnDay) && !!org,
  )

  // Staff presence today, as recorded by punches and attendance corrections.
  const attendance = useResource<Attendance[]>(
    async (signal) => {
      const page = await attendanceApi.list(
        org,
        { from: today, to: today, limit: 100, ...(branch ? { branch_id: branch } : {}) },
        signal,
      )
      return page.items
    },
    [org, today, branch ?? ''],
    canAttendance && !!org,
  )

  const todaySummary = useResource<TodaySummary>(
    (signal) => todayApi.list(org, branch, signal),
    [org, branch ?? ''],
    (canAttendance || canSchedule) && !!org,
  )

  // The signed-in person's own open punch (for Staff without the branch-wide attendance view).
  const ownShift = useResource<Attendance | null>(
    (signal) => attendanceApi.open(org, signal),
    [org, today],
    personal && canPunch && !canAttendance && !!org,
  )

  // Booking requests still waiting for a decision (the same window the requests screen reads).
  const pendingBookings = useResource<number>(
    async (signal) => {
      const page = await appointmentApi.list(
        org,
        {
          status: 'PENDING',
          from: dayStart(today, zone).toISOString(),
          to: dayStart(addDays(today, 60), zone).toISOString(),
          limit: 1,
          ...(branch ? { branch_id: branch } : {}),
        },
        signal,
      )
      return page.total
    },
    [org, today, branch ?? ''],
    canPending && !!org,
  )

  // The three figures an Accountant (or anyone else holding the permission) actually needs to act on: nothing here is
  // invented, each is the same count that screen's own filter would show, just fetched once for the signature row.
  const expensesToVerify = useResource<number>(
    async (signal) => (await financeApi.expenses(org, { status: 'SUBMITTED' }, signal)).length,
    [org],
    canVerifyExpenses && !!org,
  )
  const advancesToPay = useResource<number>(
    async (signal) => (await financeApi.advances(org, { status: 'APPROVED' }, signal)).length,
    [org],
    canPayAdvances && !!org,
  )
  const payrollToPay = useResource<number>(
    async (signal) => {
      const [approved, partial] = await Promise.all([
        financeApi.runs(org, { status: 'APPROVED' }, signal),
        financeApi.runs(org, { status: 'PARTIALLY_PAID' }, signal),
      ])
      return approved.length + partial.length
    },
    [org],
    canPayPayroll && !!org,
  )

  return {
    canFinance,
    canOps,
    canInventory,
    canStaff,
    canSchedule,
    canConfirm,
    canPending,
    canAttendance,
    canOwnDay,
    canPunch,
    canVerifyExpenses,
    canPayAdvances,
    canPayPayroll,
    personal,
    today: todaySummary,
    ownShift,
    attendance,
    pendingBookings,
    expensesToVerify,
    advancesToPay,
    payrollToPay,
    finance,
    appointmentsReport,
    inventory,
    staff,
    trend,
    todays,
  }
}
