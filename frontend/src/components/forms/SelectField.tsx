import { useId, type ComponentProps } from 'react'
import { useTranslation } from 'react-i18next'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import type { FieldError } from '@/lib/forms'

interface SelectFieldProps extends Omit<ComponentProps<'select'>, 'id'> {
  label: string
  error?: FieldError | undefined
  help?: string
}

/** Labelled native select (accessible by default, works on every phone). */
export function SelectField({ label, error, help, className, children, ...props }: SelectFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <select
        id={id}
        aria-invalid={error ? true : undefined}
        className={cn(
          'h-8 w-full rounded-lg border border-input bg-background px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50',
          className,
        )}
        {...props}
      >
        {children}
      </select>
      {help ? <p className="text-xs text-muted-foreground">{help}</p> : null}
      {error ? <p className="text-sm text-destructive">{t(error.key, { ...error.values })}</p> : null}
    </div>
  )
}
