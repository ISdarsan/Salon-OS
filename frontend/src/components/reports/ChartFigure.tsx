import { BarChart, LineChart, StackedBar } from './Charts'
import { DataTable } from './DataTable'
import { useRpt } from './useRpt'
import type { ReportTable } from '@/types/reports'

/** A table of a report, with its chart (when the report names one) drawn above it. The table is always shown. */
export function ChartFigure({ table }: { table: ReportTable }) {
  const { t, language } = useRpt()
  const hasChart = table.chart !== null && table.series.length > 0 && table.rows.length > 0
  return (
    <section className="space-y-3 rounded-2xl border bg-card p-5 shadow-card" aria-labelledby={`tbl-${table.key}`}>
      <h3
        id={`tbl-${table.key}`}
        className="flex items-center gap-2 text-base font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
      >
        {table.title}
      </h3>
      {hasChart ? (
        <figure className="space-y-2">
          {table.chart === 'bar' ? <BarChart table={table} language={language} /> : null}
          {table.chart === 'line' ? <LineChart table={table} language={language} /> : null}
          {table.chart === 'stacked' ? <StackedBar table={table} language={language} /> : null}
          <figcaption className="text-xs text-muted-foreground">{t('reports.common.chartHint')}</figcaption>
        </figure>
      ) : null}
      <DataTable table={table} />
    </section>
  )
}
