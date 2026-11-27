import { useState } from 'react'
import { PageHeader } from '@/components/inventory/ui'
import { PeriodPicker } from '@/components/reports/PeriodPicker'
import { defaultPeriod } from '@/components/reports/periods'
import { ReportBranchFilter } from '@/components/reports/ReportParts'
import { ReportSection } from '@/components/reports/ReportView'
import { useRpt, type RptKey } from '@/components/reports/useRpt'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import type { ReportKey, ReportPeriod } from '@/types/reports'

interface Section {
  key: ReportKey
  label: RptKey
}

interface FamilyProps {
  title: RptKey
  description: RptKey
  documentTitle:
    | 'reports.nav.financial'
    | 'reports.nav.appointments'
    | 'reports.nav.customers'
    | 'reports.nav.inventory'
    | 'reports.nav.staff'
    | 'reports.nav.experience'
  sections: readonly Section[]
}

/**
 * One report family: a period, a branch filter limited to the branches the server allows, and one report at a time.
 * Figures, tables, charts, completeness notes and definitions all come from the server's report envelope.
 */
function Family({ title, description, documentTitle, sections }: FamilyProps) {
  const { t } = useRpt()
  useDocumentTitle(documentTitle)
  const [period, setPeriod] = useState<ReportPeriod>(defaultPeriod)
  const [branch, setBranch] = useState('')
  const [active, setActive] = useState(0)
  const section = sections[active] ?? sections[0]!
  return (
    <section className="space-y-5">
      <PageHeader title={t(title)} description={t(description)} />
      <PeriodPicker value={period} onChange={setPeriod} />
      <div className="max-w-sm">
        <ReportBranchFilter scopeKey={section.key} value={branch} onChange={setBranch} />
      </div>
      <nav aria-label={t(title)} className="flex max-w-full gap-1 overflow-x-auto rounded-2xl bg-sunken p-1 sm:w-fit">
        {sections.map((s, i) => (
          <button
            key={s.key}
            type="button"
            aria-pressed={i === active}
            onClick={() => setActive(i)}
            className={`press shrink-0 rounded-xl px-3.5 py-2 text-sm whitespace-nowrap transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none ${
              i === active
                ? 'bg-primary font-medium text-primary-foreground shadow-card'
                : 'text-muted-foreground hover:bg-card/70 hover:text-foreground'
            }`}
          >
            {t(s.label)}
          </button>
        ))}
      </nav>
      <ReportSection reportKey={section.key} period={period} branchId={branch} />
    </section>
  )
}

export function FinancialReportPage() {
  return (
    <Family
      title="reports.pages.financial.title"
      description="reports.pages.financial.description"
      documentTitle="reports.nav.financial"
      sections={[
        { key: 'financial-summary', label: 'reports.pages.financial.summary' },
        { key: 'financial-profitability', label: 'reports.pages.financial.profitability' },
        { key: 'financial-materials-margin', label: 'reports.pages.financial.materialsMargin' },
        { key: 'financial-payments', label: 'reports.pages.financial.payments' },
        { key: 'financial-receivables', label: 'reports.pages.financial.receivables' },
        { key: 'financial-revenue-by-service', label: 'reports.pages.financial.service' },
        { key: 'financial-tax', label: 'reports.pages.financial.tax' },
        { key: 'financial-cancellations', label: 'reports.pages.financial.cancellations' },
      ]}
    />
  )
}

export function AppointmentsReportPage() {
  return (
    <Family
      title="reports.pages.appointments.title"
      description="reports.pages.appointments.description"
      documentTitle="reports.nav.appointments"
      sections={[
        { key: 'appointments-summary', label: 'reports.pages.appointments.summary' },
        { key: 'appointments-peak-times', label: 'reports.pages.appointments.peak' },
        { key: 'appointments-exceptions', label: 'reports.pages.appointments.exceptions' },
      ]}
    />
  )
}

export function CustomersReportPage() {
  return (
    <Family
      title="reports.pages.customers.title"
      description="reports.pages.customers.description"
      documentTitle="reports.nav.customers"
      sections={[
        { key: 'customers-summary', label: 'reports.pages.customers.summary' },
        { key: 'customers-retention', label: 'reports.pages.customers.retention' },
        { key: 'customers-membership', label: 'reports.pages.customers.membership' },
      ]}
    />
  )
}

export function InventoryReportPage() {
  return (
    <Family
      title="reports.pages.inventory.title"
      description="reports.pages.inventory.description"
      documentTitle="reports.nav.inventory"
      sections={[
        { key: 'inventory-summary', label: 'reports.pages.inventory.summary' },
        { key: 'inventory-consumption', label: 'reports.pages.inventory.consumption' },
        { key: 'inventory-wastage', label: 'reports.pages.inventory.wastage' },
        { key: 'inventory-reorder', label: 'reports.pages.inventory.reorder' },
      ]}
    />
  )
}

export function StaffReportPage() {
  return (
    <Family
      title="reports.pages.staff.title"
      description="reports.pages.staff.description"
      documentTitle="reports.nav.staff"
      sections={[
        { key: 'staff-performance', label: 'reports.pages.staff.performance' },
        { key: 'staff-trends', label: 'reports.pages.staff.trends' },
      ]}
    />
  )
}

export function ExperienceReportPage() {
  return (
    <Family
      title="reports.pages.experience.title"
      description="reports.pages.experience.description"
      documentTitle="reports.nav.experience"
      sections={[
        { key: 'experience-summary', label: 'reports.pages.experience.summary' },
        { key: 'experience-complaints', label: 'reports.pages.experience.complaints' },
        { key: 'experience-trends', label: 'reports.pages.experience.trends' },
      ]}
    />
  )
}
