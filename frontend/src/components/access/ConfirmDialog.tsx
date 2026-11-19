import { useEffect, useId, useRef, type ReactNode } from 'react'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'

interface ConfirmDialogProps {
  open: boolean
  title: string
  body: ReactNode
  confirmLabel: string
  workingLabel: string
  cancelLabel: string
  busy: boolean
  error?: unknown
  destructive?: boolean
  onConfirm: () => void
  onCancel: () => void
}

/**
 * Confirmation for consequential actions (suspend, revoke, delegation). It is an alert dialog that lives INSIDE the side
 * panel that opened it (a second overlay outside a modal panel would be inert and unreachable by keyboard and screen
 * readers): focus starts on Cancel, Escape cancels only this confirmation (not the panel), and it is pinned to the
 * bottom of the panel so it is always in view.
 */
export function ConfirmDialog({
  open,
  title,
  body,
  confirmLabel,
  workingLabel,
  cancelLabel,
  busy,
  error,
  destructive,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId()
  const bodyId = useId()
  const cancelRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    cancelRef.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.stopPropagation() // do not also close the panel behind the confirmation
      if (!busy) onCancel()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open, busy, onCancel])

  if (!open) return null
  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      className="sticky bottom-0 z-10 mt-4 space-y-3 border-t bg-background p-4 shadow-[0_-8px_16px_-8px_rgba(0,0,0,0.2)]"
    >
      <h2 id={titleId} className="text-base font-semibold">
        {title}
      </h2>
      <div id={bodyId} className="space-y-2 text-sm text-muted-foreground">
        {body}
      </div>
      <FormError error={error} />
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button ref={cancelRef} type="button" variant="outline" disabled={busy} onClick={onCancel}>
          {cancelLabel}
        </Button>
        <Button type="button" variant={destructive ? 'destructive' : 'default'} disabled={busy} onClick={onConfirm}>
          {busy ? workingLabel : confirmLabel}
        </Button>
      </div>
    </div>
  )
}
