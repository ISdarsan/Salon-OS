import { Star } from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { SelectField } from '@/components/forms/SelectField'
import { Badge } from '@/components/ui/badge'
import { useBranch } from '@/features/branch/useBranch'
import { cn } from '@/lib/utils'
import type { ComplaintStatus, Priority, ReviewStatus } from '@/types/feedback'
import { useFb, type FbKey } from './useFb'

const STATUS_TONE: Record<ComplaintStatus, 'default' | 'secondary' | 'destructive' | 'outline'> = {
  SUBMITTED: 'secondary',
  UNDER_REVIEW: 'secondary',
  ASSIGNED: 'secondary',
  IN_PROGRESS: 'secondary',
  WAITING_FOR_CUSTOMER: 'outline',
  RESOLVED: 'default',
  REJECTED: 'destructive',
  REOPENED: 'secondary',
  CLOSED: 'outline',
}

export function ComplaintStatusBadge({ status }: { status: ComplaintStatus }) {
  const { t } = useFb()
  return <Badge variant={STATUS_TONE[status]}>{t(`feedback.status.${status}` as FbKey)}</Badge>
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  const { t } = useFb()
  return (
    <Badge variant={priority === 'urgent' ? 'destructive' : priority === 'high' ? 'default' : 'outline'}>
      {t(`feedback.priority.${priority}` as FbKey)}
    </Badge>
  )
}

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  const { t } = useFb()
  const tone =
    status === 'PUBLISHED' ? 'default' : status === 'REJECTED' || status === 'FLAGGED' ? 'destructive' : 'outline'
  return <Badge variant={tone}>{t(`feedback.reviewStatus.${status}` as FbKey)}</Badge>
}

/** A read-only rating that is also readable without colour or shape ("4 out of 5"). */
export function Stars({ value }: { value: number }) {
  const { t } = useFb()
  return (
    <span
      role="img"
      aria-label={t('feedback.common.stars', { count: value })}
      className="inline-flex items-center gap-0.5"
    >
      {[1, 2, 3, 4, 5].map((n) => (
        <Star
          key={n}
          aria-hidden="true"
          className={cn('size-4', n <= value ? 'fill-amber-400 text-amber-500' : 'text-muted-foreground/50')}
        />
      ))}
      <span className="ml-1 text-xs tabular-nums text-muted-foreground">{value}/5</span>
    </span>
  )
}

/** Choose 1-5 stars. A real radio group: keyboard, screen readers and touch all work. */
export function StarPicker({
  value,
  onChange,
  label,
}: {
  value: number
  onChange: (value: number) => void
  label: string
}) {
  const { t } = useFb()
  const name = useId()
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-sm font-medium">{label}</legend>
      <div className="flex gap-1">
        {[1, 2, 3, 4, 5].map((n) => (
          <label
            key={n}
            className={cn(
              'flex size-11 cursor-pointer items-center justify-center rounded-lg border focus-within:ring-3 focus-within:ring-ring/50',
              n <= value ? 'border-amber-500 bg-amber-500/10' : 'hover:bg-muted',
            )}
          >
            <input
              type="radio"
              name={name}
              value={n}
              checked={value === n}
              onChange={() => onChange(n)}
              className="sr-only"
              aria-label={t('feedback.customer.starLabel', { count: n })}
            />
            <Star
              aria-hidden="true"
              className={cn('size-5', n <= value ? 'fill-amber-400 text-amber-500' : 'text-muted-foreground')}
            />
          </label>
        ))}
      </div>
    </fieldset>
  )
}

/** Branch filter limited to the branches the caller can see; "" = all of them. */
export function BranchFilter({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useFb()
  const { branches } = useBranch()
  return (
    <SelectField label={t('feedback.common.branch')} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t('feedback.common.allBranches')}</option>
      {branches.map((b) => (
        <option key={b.id} value={b.id}>
          {b.name}
        </option>
      ))}
    </SelectField>
  )
}

export function TextArea({
  label,
  value,
  onChange,
  rows = 4,
  required,
  maxLength,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  rows?: number
  required?: boolean
  maxLength?: number
}) {
  const id = useId()
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <textarea
        id={id}
        rows={rows}
        value={value}
        required={required}
        maxLength={maxLength}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-input bg-background px-2.5 py-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
      />
    </div>
  )
}

export function CardList({ children }: { children: ReactNode }) {
  return <ul className="divide-y rounded-xl border">{children}</ul>
}

export function CardRow({ children }: { children: ReactNode }) {
  return <li className="flex flex-wrap items-start justify-between gap-3 p-3">{children}</li>
}

export function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-xl border p-4">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className="mt-1 text-xl font-semibold tabular-nums">{children}</div>
    </div>
  )
}
