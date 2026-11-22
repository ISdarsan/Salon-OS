import { useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'

interface ConfirmDialogProps {
  title: string
  description?: string
  confirmLabel: string
  /** Ask for a written reason (required when `reasonRequired`). */
  askReason?: boolean
  reasonRequired?: boolean
  reasonLabel?: string
  destructive?: boolean
  onConfirm: (reason: string) => Promise<unknown>
  onClose: () => void
}

/** A confirmation step for consequential actions. Failures stay visible in the dialog; nothing is closed on error. */
export function ConfirmDialog({
  title,
  description,
  confirmLabel,
  askReason = false,
  reasonRequired = false,
  reasonLabel,
  destructive = false,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const { t } = useTranslation()
  const reasonId = useId()
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [missing, setMissing] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (reasonRequired && reason.trim().length < 3) {
      setMissing(true)
      return
    }
    setBusy(true)
    setFailure(null)
    try {
      await onConfirm(reason.trim())
      onClose()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="bottom" className="mx-auto w-full max-w-lg rounded-t-3xl pb-5 sm:max-w-lg">
        <span aria-hidden="true" className="mx-auto mt-2 h-1 w-10 rounded-full bg-border" />
        <SheetHeader>
          <SheetTitle>{title}</SheetTitle>
          {description ? <SheetDescription>{description}</SheetDescription> : null}
        </SheetHeader>
        <form className="space-y-4 px-4" onSubmit={(event) => void submit(event)} noValidate>
          {askReason ? (
            <div className="space-y-1.5">
              <Label htmlFor={reasonId}>{reasonLabel ?? t('confirm.reason')}</Label>
              <textarea
                id={reasonId}
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value)
                  setMissing(false)
                }}
                aria-invalid={missing ? true : undefined}
                rows={3}
                className="w-full rounded-xl border border-input bg-card px-3 py-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
              />
              {missing ? <p className="text-sm text-destructive">{t('confirm.reasonRequired')}</p> : null}
            </div>
          ) : null}
          <FormError error={failure} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('actions.cancel')}
            </Button>
            <Button type="submit" variant={destructive ? 'destructive' : 'default'} disabled={busy}>
              {busy ? t('actions.saving') : confirmLabel}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}
