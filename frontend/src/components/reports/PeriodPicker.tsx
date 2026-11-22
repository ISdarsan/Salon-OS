import { useState } from 'react'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { periodProblem, presetRange, type Preset } from './periods'
import { useRpt } from './useRpt'
import type { ReportPeriod } from '@/types/reports'

const PRESETS: Exclude<Preset, 'custom'>[] = [
  'today',
  'last7',
  'last30',
  'last90',
  'thisMonth',
  'lastMonth',
  'thisQuarter',
  'thisYear',
]

export function PeriodPicker({ value, onChange }: { value: ReportPeriod; onChange: (next: ReportPeriod) => void }) {
  const { t } = useRpt()
  const [preset, setPreset] = useState<Preset>('thisMonth')
  const [draft, setDraft] = useState({ from: value.from, to: value.to })
  const problem = periodProblem(draft.from, draft.to)
  const apply = (from: string, to: string) => {
    setDraft({ from, to })
    if (!periodProblem(from, to) && from && to) onChange({ ...value, from, to })
  }
  return (
    <div
      className="grid gap-3 rounded-2xl border bg-card p-4 shadow-card sm:grid-cols-2 lg:grid-cols-4"
      role="group"
      aria-label={t('reports.common.period')}
    >
      <SelectField
        label={t('reports.periods.label')}
        value={preset}
        onChange={(e) => {
          const next = e.target.value as Preset
          setPreset(next)
          if (next !== 'custom') {
            const range = presetRange(next)
            apply(range.from, range.to)
          }
        }}
      >
        {PRESETS.map((p) => (
          <option key={p} value={p}>
            {t(`reports.periods.${p}`)}
          </option>
        ))}
        <option value="custom">{t('reports.periods.custom')}</option>
      </SelectField>
      <FormField
        label={t('reports.common.from')}
        type="date"
        value={draft.from}
        onChange={(e) => {
          setPreset('custom')
          apply(e.target.value, draft.to)
        }}
      />
      <FormField
        label={t('reports.common.to')}
        type="date"
        value={draft.to}
        onChange={(e) => {
          setPreset('custom')
          apply(draft.from, e.target.value)
        }}
      />
      <CheckField
        label={t('reports.common.compare')}
        checked={value.compare}
        onChange={(e) => onChange({ ...value, compare: e.target.checked })}
      />
      {problem ? (
        <p role="alert" className="text-sm text-destructive sm:col-span-2 lg:col-span-4">
          {problem === 'order' ? t('reports.common.periodOrder') : t('reports.common.periodTooLong')}
        </p>
      ) : null}
    </div>
  )
}
