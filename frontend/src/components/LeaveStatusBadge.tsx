import { useTranslation } from 'react-i18next'
import { Badge } from '@/components/ui/badge'

const VARIANT = {
  PENDING: 'warning',
  MANAGER_APPROVED: 'warning',
  APPROVED: 'success',
  REJECTED: 'destructive',
  CANCELLED: 'secondary',
} as const

/** A leave request's state as a coloured chip; the word is always there too, so colour is never the only signal. */
export function LeaveStatusBadge({ status }: { status: keyof typeof VARIANT }) {
  const { t } = useTranslation()
  return <Badge variant={VARIANT[status] ?? 'secondary'}>{t(`leaveStatus.${status}`)}</Badge>
}
