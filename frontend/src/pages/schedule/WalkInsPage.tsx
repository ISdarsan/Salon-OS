import { Footprints } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { AppointmentSheet } from '@/components/scheduling/AppointmentSheet'
import { BookingSheet } from '@/components/scheduling/BookingSheet'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useSchedulingZone } from '@/hooks/useSchedulingZone'
import { addDays, dateKey, dayStart, formatTimeIn } from '@/lib/datetime'
import { appointmentApi } from '@/services/phase4Service'

/** Today's walk-ins for the selected branch: who is waiting, who is being served, who is done. */
export function WalkInsPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.walkIns')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const { timeZone } = useSchedulingZone()
  const organizationId = current?.id ?? ''
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [registering, setRegistering] = useState(false)

  const [today] = useState(() => dateKey(new Date(), timeZone))
  const queue = useResource(
    (signal) =>
      appointmentApi.list(
        organizationId,
        {
          source: ['walk_in'],
          from: dayStart(today, timeZone).toISOString(),
          to: dayStart(addDays(today, 1), timeZone).toISOString(),
          limit: 200,
          ...(selectedBranchId ? { branch_id: selectedBranchId } : {}),
        },
        signal,
      ),
    [organizationId, selectedBranchId, today, timeZone],
    !!organizationId,
  )
  const selected = queue.data?.items.find((a) => a.id === selectedId) ?? null

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">{t('walkIns.title')}</h1>
          <p className="max-w-2xl text-muted-foreground">{t('walkIns.description')}</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={queue.reload}>
            {t('walkIns.refresh')}
          </Button>
          <Button onClick={() => setRegistering(true)}>{t('walkIns.register')}</Button>
        </div>
      </div>
      <DataBoundary
        resource={queue}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Footprints}
        emptyTitle={t('walkIns.emptyTitle')}
        emptyDescription={t('walkIns.emptyDescription')}
        loadFailed={t('walkIns.loadFailed')}
      >
        {(page) => (
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-left text-sm">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  {(['arrived', 'customer', 'services', 'stylist', 'state'] as const).map((column) => (
                    <th key={column} scope="col" className="px-4 py-2 font-medium">
                      {t(`walkIns.columns.${column}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.items.map((item) => (
                  <tr key={item.id} className="border-b last:border-0">
                    <td className="px-4 py-3">
                      {item.arrival_at ? formatTimeIn(item.arrival_at, item.timezone ?? timeZone, i18n.language) : '—'}
                    </td>
                    <th scope="row" className="px-4 py-3 font-medium">
                      <button
                        type="button"
                        className="text-left underline-offset-4 hover:underline"
                        onClick={() => setSelectedId(item.id)}
                      >
                        {item.customer?.full_name ?? t('calendar.unknownCustomer')}
                      </button>
                    </th>
                    <td className="px-4 py-3">{item.services.map((s) => s.name).join(', ')}</td>
                    <td className="px-4 py-3">
                      {item.staff?.name ??
                        (item.requested_staff
                          ? t('requests.preferred', { name: item.requested_staff.name })
                          : t('calendar.unassigned'))}
                    </td>
                    <td className="px-4 py-3">{t(`serviceState.${item.service_state}`)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </DataBoundary>
      {selected ? (
        <AppointmentSheet
          key={selected.id}
          organizationId={organizationId}
          appointment={selected}
          onClose={() => setSelectedId(null)}
          onChanged={queue.reload}
        />
      ) : null}
      {registering ? (
        <BookingSheet
          organizationId={organizationId}
          mode="walk-in"
          onClose={() => setRegistering(false)}
          onSaved={() => {
            setRegistering(false)
            queue.reload()
          }}
        />
      ) : null}
    </section>
  )
}
