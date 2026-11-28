import { IndianRupee } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { BranchFilter, CardList, CardRow, Initial, Money } from '@/components/finance/shared'
import { today } from '@/components/finance/values'
import { useFin } from '@/components/finance/useFin'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { FilterBar } from '@/components/ui/surface'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { financeApi } from '@/services/financeService'
import { staffApi } from '@/services/phase3Service'
import type { Salary } from '@/types/finance'

/** Salary structures with their history. Only people with salary.manage can set or end one. */
export function SalariesPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.salaries')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const [branch, setBranch] = useState(selectedBranchId ?? '')
  const [history, setHistory] = useState(false)
  const list = useResource(
    (signal) => financeApi.salaries(org, { branch_id: branch, include_inactive: history }, signal),
    [org, branch, history],
    !!org,
  )
  const canManage = !!selectedBranchId && permissions.can(Perm.SALARY_MANAGE, selectedBranchId)
  // HR drafts (salary.draft); a draft changes nothing until the Admin (salary.manage) approves it
  const canDraft = !!selectedBranchId && permissions.can(Perm.SALARY_DRAFT, selectedBranchId)
  const canPropose = canManage || canDraft
  const decide = useAction()
  const staff = useResource(
    (signal) => staffApi.list(org, { branch_id: selectedBranchId ?? '', limit: 200 }, signal),
    [org, selectedBranchId],
    !!org && canPropose,
  )
  const [staffId, setStaffId] = useState('')
  const [amount, setAmount] = useState('')
  const [from, setFrom] = useState(today())
  const save = useAction()
  const [ending, setEnding] = useState<Salary | null>(null)
  const [endDate, setEndDate] = useState(today())
  const [endReason, setEndReason] = useState('')
  const end = useAction()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!selectedBranchId) return
    void save.run(async () => {
      await financeApi.createSalary(org, {
        staff_id: staffId,
        branch_id: selectedBranchId,
        monthly_salary: amount,
        effective_from: from,
      })
      setAmount('')
      list.reload()
    })
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.salaries.title')} description={t('finance.salaries.description')} />
      {canPropose ? (
        <form
          onSubmit={submit}
          className="grid max-w-3xl gap-3 rounded-2xl border bg-card p-5 shadow-card md:grid-cols-4 md:items-end"
        >
          <SelectField
            label={t('finance.salaries.staff')}
            value={staffId}
            onChange={(e) => setStaffId(e.target.value)}
            required
          >
            <option value="">{t('finance.salaries.chooseStaff')}</option>
            {staff.data?.items.map((s) => (
              <option key={s.id} value={s.id}>
                {s.full_name}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('finance.salaries.monthly')}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            required
          />
          <FormField
            label={t('finance.salaries.from')}
            type="date"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
            required
          />
          <Button type="submit" disabled={save.busy || !staffId || !amount}>
            {canManage ? t('finance.salaries.add') : t('finance.salaries.propose')}
          </Button>
          {!canManage ? (
            <p className="text-xs text-muted-foreground md:col-span-4">{t('finance.salaries.proposeHelp')}</p>
          ) : null}
          <div className="md:col-span-4">
            <FormError error={save.failure} />
          </div>
        </form>
      ) : null}
      <FilterBar className="sm:grid-cols-2 sm:items-end">
        <BranchFilter value={branch} onChange={setBranch} />
        <CheckField
          label={t('finance.salaries.ended')}
          checked={history}
          onChange={(e) => setHistory(e.target.checked)}
        />
      </FilterBar>
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={IndianRupee}
        emptyTitle={t('finance.salaries.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(rows) => (
          <CardList>
            {rows.map((s) => (
              <CardRow key={s.id} accent={!s.effective_to && s.status === 'active' ? 'good' : undefined}>
                <Initial name={s.staff_name} />
                <div className="min-w-0 flex-1 basis-56">
                  <div className="font-medium">{s.staff_name}</div>
                  <div className="text-xs text-muted-foreground">
                    {t('finance.salaries.from')} {s.effective_from}
                    {s.effective_to ? ` · ${t('finance.salaries.to')} ${s.effective_to}` : ''}
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-base font-semibold">
                    <Money value={s.monthly_salary} />
                  </span>
                  <Badge variant={s.effective_to || s.status !== 'active' ? 'outline' : 'default'}>
                    {s.status === 'draft'
                      ? t('finance.salaries.waiting')
                      : s.status === 'rejected'
                        ? t('finance.salaries.rejected')
                        : s.effective_to || s.status !== 'active'
                          ? t('finance.salaries.ended')
                          : t('finance.salaries.current')}
                  </Badge>
                  {s.status === 'draft' && permissions.can(Perm.SALARY_MANAGE, s.branch_id) ? (
                    <>
                      <Button
                        size="sm"
                        disabled={decide.busy}
                        onClick={() =>
                          void decide.run(async () => {
                            await financeApi.approveSalary(org, s.id)
                            list.reload()
                          })
                        }
                      >
                        {t('finance.salaries.approve')}
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={decide.busy}
                        onClick={() =>
                          void decide.run(async () => {
                            await financeApi.rejectSalary(org, s.id)
                            list.reload()
                          })
                        }
                      >
                        {t('finance.salaries.reject')}
                      </Button>
                    </>
                  ) : null}
                  {permissions.can(Perm.SALARY_MANAGE, s.branch_id) && !s.effective_to && s.status === 'active' ? (
                    <Button size="sm" variant="ghost" onClick={() => setEnding(ending?.id === s.id ? null : s)}>
                      {t('finance.salaries.end')}
                    </Button>
                  ) : null}
                </div>
                {ending?.id === s.id ? (
                  <form
                    className="grid w-full gap-2 sm:grid-cols-[12rem_1fr_auto] sm:items-end"
                    onSubmit={(event) => {
                      event.preventDefault()
                      void end.run(async () => {
                        await financeApi.endSalary(org, s.id, { effective_to: endDate, reason: endReason })
                        setEnding(null)
                        setEndReason('')
                        list.reload()
                      })
                    }}
                  >
                    <FormField
                      label={t('finance.salaries.endDate')}
                      type="date"
                      value={endDate}
                      onChange={(e) => setEndDate(e.target.value)}
                      required
                    />
                    <FormField
                      label={t('finance.common.reason')}
                      value={endReason}
                      onChange={(e) => setEndReason(e.target.value)}
                    />
                    <Button type="submit" disabled={end.busy || endReason.trim().length < 3}>
                      {t('finance.common.confirm')}
                    </Button>
                    <div className="sm:col-span-3">
                      <FormError error={end.failure} />
                    </div>
                  </form>
                ) : null}
              </CardRow>
            ))}
          </CardList>
        )}
      </DataBoundary>
      <FormError error={decide.failure} />
    </section>
  )
}
