import { useTranslation } from 'react-i18next'
import { Badge } from '@/components/ui/badge'

const VARIANT: Record<string, 'default' | 'secondary' | 'outline'> = {
  active: 'default',
  draft: 'outline',
  inactive: 'secondary',
  archived: 'secondary',
  ended: 'secondary',
}

/** A translated status chip. Unknown statuses are shown as-is rather than hidden. */
export function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation()
  const known = status in VARIANT
  return (
    <Badge variant={VARIANT[status] ?? 'outline'}>
      {known ? t(`status.${status as 'draft' | 'active' | 'inactive' | 'archived' | 'ended'}`) : status}
    </Badge>
  )
}
