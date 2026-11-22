import { useMemo, useState } from 'react'
import { geometry, formatValue, NUMERIC_KINDS } from './format'
import { useRpt } from './useRpt'
import type { ReportTable } from '@/types/reports'

/**
 * A report table: a real <table> with a caption, column headers and sortable columns (buttons, so the keyboard and
 * screen readers work). Every chart is paired with one of these, so the numbers are always available as text.
 */
export function DataTable({ table }: { table: ReportTable }) {
  const { t, language } = useRpt()
  const [sort, setSort] = useState<{ key: string; dir: 'asc' | 'desc' } | null>(null)
  const rows = useMemo(() => {
    if (!sort) return table.rows
    const column = table.columns.find((c) => c.key === sort.key)
    const numeric = column ? NUMERIC_KINDS.includes(column.kind) : false
    const sign = sort.dir === 'asc' ? 1 : -1
    return [...table.rows].sort((a, b) => {
      const x = a[sort.key] ?? ''
      const y = b[sort.key] ?? ''
      if (numeric) return sign * (geometry(x) - geometry(y))
      return sign * x.localeCompare(y)
    })
  }, [table, sort])
  const toggle = (key: string) =>
    setSort((s) => (s?.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' }))

  return (
    <div className="space-y-1">
      <div className="overflow-x-auto rounded-xl border" tabIndex={0} role="region" aria-label={table.title}>
        <table className="w-full text-left text-sm">
          <caption className="sr-only">{table.title}</caption>
          <thead className="sticky top-0 bg-muted/70 text-xs tracking-wide text-muted-foreground uppercase backdrop-blur">
            <tr>
              {table.columns.map((c) => {
                const numeric = NUMERIC_KINDS.includes(c.kind)
                const active = sort?.key === c.key
                return (
                  <th
                    key={c.key}
                    scope="col"
                    aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
                    className={`px-3 py-2 font-medium ${numeric ? 'text-right' : ''}`}
                  >
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 rounded text-left hover:underline focus-visible:outline focus-visible:outline-2"
                      onClick={() => toggle(c.key)}
                      aria-label={t('reports.common.sortBy', { column: c.label })}
                    >
                      {c.label}
                      <span aria-hidden="true">{active ? (sort.dir === 'asc' ? '▲' : '▼') : ''}</span>
                    </button>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td className="px-3 py-3 text-muted-foreground" colSpan={table.columns.length}>
                  {t('reports.common.noData')}
                </td>
              </tr>
            ) : (
              rows.map((row, i) => (
                <tr key={i} className="border-t transition-colors duration-150 hover:bg-muted/40">
                  {table.columns.map((c) => (
                    <td
                      key={c.key}
                      className={`px-3 py-2 ${NUMERIC_KINDS.includes(c.kind) ? 'text-right tabular-nums' : ''}`}
                    >
                      {formatValue(row[c.key], c.kind, language)}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {table.note ? <p className="text-xs text-muted-foreground">{table.note}</p> : null}
    </div>
  )
}
