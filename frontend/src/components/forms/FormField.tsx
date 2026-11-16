import { useId, type ComponentProps } from 'react'
import { useTranslation } from 'react-i18next'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { FieldError } from '@/lib/forms'

interface FormFieldProps extends Omit<ComponentProps<typeof Input>, 'id' | 'aria-invalid'> {
  label: string
  error?: FieldError | undefined
}

/** Labelled input with an accessible, translated error message. */
export function FormField({ label, error, ...inputProps }: FormFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  const errorId = `${id}-error`
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        {...inputProps}
      />
      {error ? (
        <p id={errorId} className="text-sm text-destructive">
          {t(error.key, { ...error.values })}
        </p>
      ) : null}
    </div>
  )
}
