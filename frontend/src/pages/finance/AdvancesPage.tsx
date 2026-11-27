import { HandCoins } from 'lucide-react'
import { useState } from 'react'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import {
  BranchFilter,
  CardList,
  CardRow,
  Figure,
  Initial,
  Money,
  PaymentSheet,
  StateBadge,
} from '@/components/finance/shared'
import { useFin } from '@/components/finance/useFin'
import { Button } from '@/components/ui/button'
import { FilterBar } from '@/components/ui/surface'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useSession } from '@/features/session/useSession'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { financeApi, saveBlob } from '@/services/financeService'
import type { Advance } from '@/types/finance'

/** Branch advances: HR reviews, the Admin approves, the Accountant pays; follow the outstanding balance. Recovery happens when payroll is finalized. */
export function AdvancesPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.advances')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const { state } = useSession()
  const myProfileId = state.status === 'ready' ? state.me.profile.id : null
  const [branch, setBranch] = useState(selectedBranchId ?? '')
  const [status, setStatus] = useState('REQUESTED')
  const list = useResource(
    (signal) => financeApi.advances(org, { branch_id: branch, status }, signal),
    [org, branch, status],
    !!org,
  )
  const summary = useResource(
    (signal) => financeApi.advanceSummary(org, { branch_id: branch }, signal),
    [org, branch, list.data],
    !!org,
  )
  const act = useAction()
  const [rejecting, setRejecting] = useState<Advance | null>(null)
  const [reviewing, setReviewing] = useState<Advance | null>(null)
  const [paying, setPaying] = useState<Advance | null>(null)
  const reload = () => {
    list.reload()
    summary.reload()
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.advances.title')} description={t('finance.advances.description')} />
      {summary.data ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Figure label={t('finance.advances.total')}>{summary.data.total}</Figure>
          <Figure label={t('finance.advances.pending')}>{summary.data.requested}</Figure>
          <Figure label={t('finance.state.APPROVED')}>{summary.data.approved}</Figure>
          <Figure label={t('finance.advances.outstanding')}>
            <Money value={summary.data.outstanding_amount} />
          </Figure>
        </div>
      ) : null}
      <FilterBar className="sm:items-end">
        <BranchFilter value={branch} onChange={setBranch} />
        <SelectField label={t('finance.common.status')} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t('finance.advances.filterAll')}</option>
          <option value="REQUESTED">{t('finance.state.REQUESTED')}</option>
          <option value="REVIEWED">{t('finance.state.REVIEWED')}</option>
          <option value="APPROVED">{t('finance.state.APPROVED')}</option>
          <option value="outstanding">{t('finance.advances.filterOutstanding')}</option>
          <option value="RECOVERED">{t('finance.state.RECOVERED')}</option>
          <option value="REJECTED">{t('finance.state.REJECTED')}</option>
        </SelectField>
        <Button
          variant="outline"
          onClick={() =>
            void act.run(async () =>
              saveBlob(await financeApi.advancesCsv(org, { branch_id: branch, status }), 'advances.csv'),
            )
          }
        >
          {t('finance.common.export')}
        </Button>
      </FilterBar>
      <FormError error={act.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={HandCoins}
        emptyTitle={t('finance.advances.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(rows) => (
          <CardList>
            {rows.map((a) => {
              const mine = a.requested_by === myProfileId
              const canReview = !mine && permissions.can(Perm.ADVANCE_REVIEW, a.branch_id)
              const canDecide = !mine && permissions.can(Perm.ADVANCE_APPROVE, a.branch_id)
              const canPay = !mine && permissions.can(Perm.ADVANCE_PAY, a.branch_id)
              return (
                <CardRow key={a.id} accent={a.status === 'REQUESTED' ? 'warn' : undefined}>
                  <Initial name={a.staff_name} />
                  <div className="min-w-0 flex-1 basis-56">
                    <div className="font-medium">{a.staff_name}</div>
                    <div className="text-xs text-muted-foreground">
                      {a.request_date} · {t('finance.advances.forMonth')} {a.target_period.slice(0, 7)} · {a.reason}
                    </div>
                    {a.rejection_reason ? <div className="text-xs">{a.rejection_reason}</div> : null}
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span>
                      {t('finance.advances.requested')} <Money value={a.amount_requested} />
                    </span>
                    {a.paid_amount ? (
                      <span>
                        {t('finance.advances.outstanding')} <Money value={a.outstanding} />
                      </span>
                    ) : null}
                    <StateBadge state={a.status} />
                    {a.status === 'REQUESTED' && canReview ? (
                      <Button size="sm" disabled={act.busy} onClick={() => setReviewing(a)}>
                        {t('finance.advances.review')}
                      </Button>
                    ) : null}
                    {a.status === 'REQUESTED' && canDecide ? (
                      <Button size="sm" variant="outline" onClick={() => setRejecting(a)}>
                        {t('finance.common.reject')}
                      </Button>
                    ) : null}
                    {a.status === 'REVIEWED' ? (
                      <span className="text-xs text-muted-foreground">{t('finance.advances.reviewedByHr')}</span>
                    ) : null}
                    {a.status === 'REVIEWED' && canDecide ? (
                      <>
                        <Button
                          size="sm"
                          disabled={act.busy}
                          onClick={() =>
                            void act.run(async () => {
                              await financeApi.approveAdvance(org, a.id)
                              reload()
                            })
                          }
                        >
                          {t('finance.common.approve')}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => setRejecting(a)}>
                          {t('finance.common.reject')}
                        </Button>
                      </>
                    ) : null}
                    {a.status === 'APPROVED' && canPay ? (
                      <Button size="sm" onClick={() => setPaying(a)}>
                        {t('finance.common.recordPayment')}
                      </Button>
                    ) : null}
                  </div>
                </CardRow>
              )
            })}
          </CardList>
        )}
      </DataBoundary>
      {reviewing ? (
        <ConfirmDialog
          title={t('finance.advances.reviewTitle')}
          description={`${reviewing.staff_name ?? ''} · ₹${reviewing.amount_requested}`}
          confirmLabel={t('finance.advances.review')}
          askReason
          reasonRequired
          reasonLabel={t('finance.advances.reviewNote')}
          onConfirm={async (note) => {
            await financeApi.reviewAdvance(org, reviewing.id, note)
            reload()
          }}
          onClose={() => setReviewing(null)}
        />
      ) : null}
      {rejecting ? (
        <ConfirmDialog
          title={t('finance.advances.rejectTitle')}
          description={`${rejecting.staff_name ?? ''} · ₹${rejecting.amount_requested}`}
          confirmLabel={t('finance.common.reject')}
          askReason
          reasonRequired
          reasonLabel={t('finance.common.reason')}
          destructive
          onConfirm={async (reason) => {
            await financeApi.rejectAdvance(org, rejecting.id, reason)
            reload()
          }}
          onClose={() => setRejecting(null)}
        />
      ) : null}
      {paying ? (
        <PaymentSheet
          title={`${t('finance.common.recordPayment')}: ${paying.staff_name ?? ''}`}
          askAmount
          defaultAmount={paying.amount_approved ?? paying.amount_requested}
          onSubmit={async (input) => {
            await financeApi.payAdvance(org, paying.id, { ...input, amount: input.amount ?? '' })
            reload()
          }}
          onClose={() => setPaying(null)}
        />
      ) : null}
    </section>
  )
}
