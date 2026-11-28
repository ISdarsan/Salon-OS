import { useTranslation } from 'react-i18next'
import type { AlertRow } from '@/components/dashboard/Section'
import { metricOf, type useDashboardData } from '@/features/dashboard/useDashboardData'

type Data = ReturnType<typeof useDashboardData>

/** Operational alerts from figures the reports already compute. Only non-zero counts are listed. */
export function useAlerts(data: Data): AlertRow[] {
  const { t } = useTranslation()
  const count = (key: string, source: Data['finance']) => Number(metricOf(source.data, key)?.value ?? 0)
  const rows: AlertRow[] = []
  const openPast = count('appointments_open_past', data.appointmentsReport)
  const notInvoiced = count('completed_not_invoiced', data.appointmentsReport)
  const below = count('below_minimum', data.inventory)
  const expired = count('expired_not_written_off', data.inventory)
  const toVerify = data.expensesToVerify.data ?? 0
  const toPayAdvances = data.advancesToPay.data ?? 0
  const toPayPayroll = data.payrollToPay.data ?? 0
  if (toVerify > 0)
    rows.push({ key: 'expenses-verify', text: t('dashboard.alerts.expensesToVerify', { count: toVerify }), to: '/expenses' })
  if (toPayAdvances > 0)
    rows.push({ key: 'advances-pay', text: t('dashboard.alerts.advancesToPay', { count: toPayAdvances }), to: '/advances' })
  if (toPayPayroll > 0)
    rows.push({ key: 'payroll-pay', text: t('dashboard.alerts.payrollToPay', { count: toPayPayroll }), to: '/payroll' })
  if (openPast > 0)
    rows.push({ key: 'open-past', text: t('dashboard.alerts.openPast', { count: openPast }), to: '/schedule' })
  if (notInvoiced > 0)
    rows.push({
      key: 'not-invoiced',
      text: t('dashboard.alerts.notInvoiced', { count: notInvoiced }),
      to: '/billing/invoices',
    })
  if (below > 0)
    rows.push({ key: 'below', text: t('dashboard.alerts.belowMinimum', { count: below }), to: '/inventory/stock' })
  if (expired > 0)
    rows.push({ key: 'expired', text: t('dashboard.alerts.expired', { count: expired }), to: '/inventory/expiry' })
  return rows
}
