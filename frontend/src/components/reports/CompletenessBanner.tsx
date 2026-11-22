import { useRpt } from './useRpt'
import type { Completeness, ExcludedBranch } from '@/types/reports'

/**
 * What a report does not include or only estimates. Warnings carry the word "Warning" as text, so the difference
 * between a warning and a note never depends on colour.
 */
export function CompletenessBanner({ items, excluded }: { items: Completeness[]; excluded: ExcludedBranch[] }) {
  const { t } = useRpt()
  const notes = items.filter((i) => i.code !== 'branch_excluded')
  return (
    <section
      aria-label={t('reports.common.completeness')}
      className="space-y-2 rounded-xl border bg-muted/30 p-3 text-sm"
    >
      <h2 className="font-medium">{t('reports.common.completeness')}</h2>
      <ul className="space-y-1">
        <li data-testid="excluded-branch-count" role="status">
          {excluded.length > 0 ? <strong>{t('reports.common.warning')}: </strong> : null}
          {t('reports.common.excludedCount', { count: excluded.length })} {t('reports.common.excludedNote')}
        </li>
        {excluded.map((b) => (
          <li key={b.id} role="status">
            <strong>{t('reports.common.warning')}: </strong>
            {t('reports.common.excludedBranch', { name: b.name, reason: b.reason })}
          </li>
        ))}
        {notes.map((n) => (
          <li key={n.code} role="status">
            {n.severity === 'warning' ? <strong>{t('reports.common.warning')}: </strong> : null}
            {n.message}
          </li>
        ))}
      </ul>
    </section>
  )
}
