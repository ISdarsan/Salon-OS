import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/button'

interface PagerProps {
  offset: number
  limit: number
  total: number
  onChange: (offset: number) => void
}

export function Pager({ offset, limit, total, onChange }: PagerProps) {
  const { t } = useTranslation()
  if (total <= limit) return null
  const from = offset + 1
  const to = Math.min(offset + limit, total)
  return (
    <nav
      className="flex items-center justify-between gap-3 text-sm"
      aria-label={t('actions.pageRange', { from, to, total })}
    >
      <span className="text-muted-foreground">{t('actions.pageRange', { from, to, total })}</span>
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          {t('actions.previous')}
        </Button>
        <Button variant="outline" size="sm" disabled={to >= total} onClick={() => onChange(offset + limit)}>
          {t('actions.next')}
        </Button>
      </div>
    </nav>
  )
}
