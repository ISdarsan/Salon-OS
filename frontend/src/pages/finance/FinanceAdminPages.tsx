import { Settings2, Tags } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { CardList, CardRow } from '@/components/finance/shared'
import { useFin } from '@/components/finance/useFin'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { financeApi } from '@/services/financeService'
import type { BranchFinance, FinanceSettings, SalaryDivisor } from '@/types/finance'

/** Owner: expense categories (deactivate, never delete). */
export function ExpenseCategoriesPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.categories')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const list = useResource((signal) => financeApi.categories(org, true, signal), [org], !!org)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const save = useAction()
  const toggle = useAction()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void save.run(async () => {
      await financeApi.createCategory(org, {
        name: name.trim(),
        description: description.trim() || null,
        is_active: true,
      })
      setName('')
      setDescription('')
      list.reload()
    })
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.categories.title')} description={t('finance.categories.description')} />
      <form
        onSubmit={submit}
        className="grid max-w-3xl gap-3 rounded-2xl border bg-card p-5 shadow-card md:grid-cols-3 md:items-end"
      >
        <FormField
          label={t('finance.categories.name')}
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <FormField
          label={t('finance.categories.descriptionField')}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        <Button type="submit" disabled={save.busy || !name.trim()}>
          {t('finance.categories.add')}
        </Button>
        <div className="md:col-span-3">
          <FormError error={save.failure} />
        </div>
      </form>
      <FormError error={toggle.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={Tags}
        emptyTitle={t('finance.categories.title')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(rows) => (
          <CardList>
            {rows.map((c) => (
              <CardRow key={c.id}>
                <div className="min-w-0 flex-1 basis-56">
                  <div className="font-medium">{c.name}</div>
                  {c.description ? <div className="text-xs text-muted-foreground">{c.description}</div> : null}
                </div>
                <div className="flex items-center gap-2">
                  {c.in_use ? (
                    <span className="text-xs text-muted-foreground">{t('finance.categories.inUse')}</span>
                  ) : null}
                  <Badge variant={c.is_active ? 'default' : 'outline'}>
                    {c.is_active ? t('finance.categories.active') : t('finance.categories.inactive')}
                  </Badge>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={toggle.busy}
                    onClick={() =>
                      void toggle.run(async () => {
                        await financeApi.updateCategory(org, c.id, {
                          name: c.name,
                          description: c.description,
                          is_active: !c.is_active,
                        })
                        list.reload()
                      })
                    }
                  >
                    {c.is_active ? t('finance.categories.deactivate') : t('finance.categories.activate')}
                  </Button>
                </div>
              </CardRow>
            ))}
          </CardList>
        )}
      </DataBoundary>
    </section>
  )
}

const blank = (value: string) => (value.trim() === '' ? null : value.trim())

/** Owner: payroll date, divisor, expense approval limit, self-approval, advance limit; branch overrides. */
export function FinanceSettingsPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.settings')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const bundle = useResource((signal) => financeApi.settings(org, signal), [org], !!org)
  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.settings.title')} description={t('finance.settings.description')} />
      <DataBoundary
        resource={bundle}
        isEmpty={() => false}
        emptyIcon={Settings2}
        emptyTitle={t('finance.settings.title')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(data) => (
          <>
            <OrganizationForm org={org} settings={data.organization} onSaved={bundle.reload} />
            <section className="space-y-3" aria-labelledby="fin-branches">
              <h2 id="fin-branches" className="text-base font-semibold">
                {t('finance.settings.branches')}
              </h2>
              <p className="max-w-2xl text-sm text-muted-foreground">{t('finance.settings.billingLimitsHelp')}</p>
              <CardList>
                {data.branches.map((b) => (
                  <BranchForm key={b.branch_id} org={org} branch={b} onSaved={bundle.reload} />
                ))}
              </CardList>
            </section>
          </>
        )}
      </DataBoundary>
    </section>
  )
}

function OrganizationForm({ org, settings, onSaved }: { org: string; settings: FinanceSettings; onSaved: () => void }) {
  const { t } = useFin()
  const [day, setDay] = useState(settings.payroll_processing_day?.toString() ?? '')
  const [divisor, setDivisor] = useState<SalaryDivisor>(settings.salary_divisor)
  const [limit, setLimit] = useState(settings.manager_expense_limit ?? '')
  const [self, setSelf] = useState(settings.allow_self_approval)
  const [advance, setAdvance] = useState(settings.advance_limit_percent ?? '')
  const [reorder, setReorder] = useState(settings.reorder_manager_limit ?? '')
  const save = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void save.run(async () => {
      await financeApi.saveSettings(org, {
        payroll_processing_day: day ? Number(day) : null,
        salary_divisor: divisor,
        manager_expense_limit: blank(limit),
        allow_self_approval: self,
        advance_limit_percent: blank(advance),
        reorder_manager_limit: blank(reorder),
      })
      onSaved()
    })
  }
  return (
    <form onSubmit={submit} className="grid max-w-3xl gap-4 rounded-2xl border bg-card p-5 shadow-card md:grid-cols-2">
      <FormField
        label={t('finance.settings.payrollDay')}
        type="number"
        min={1}
        max={28}
        value={day}
        onChange={(e) => setDay(e.target.value)}
      />
      <SelectField
        label={t('finance.settings.divisor')}
        value={divisor}
        onChange={(e) => setDivisor(e.target.value as SalaryDivisor)}
      >
        <option value="calendar_days">{t('finance.settings.divisorCalendar')}</option>
        <option value="fixed_30">{t('finance.settings.divisorFixed')}</option>
      </SelectField>
      <p className="text-xs text-muted-foreground md:col-span-2">{t('finance.settings.payrollDayHelp')}</p>
      <FormField
        label={t('finance.settings.expenseLimit')}
        inputMode="decimal"
        value={limit}
        onChange={(e) => setLimit(e.target.value)}
      />
      <FormField
        label={t('finance.settings.advanceLimit')}
        inputMode="decimal"
        value={advance}
        onChange={(e) => setAdvance(e.target.value)}
      />
      <FormField
        label={t('finance.settings.reorderLimit')}
        inputMode="decimal"
        value={reorder}
        onChange={(e) => setReorder(e.target.value)}
      />
      <p className="text-xs text-muted-foreground md:col-span-2">
        {t('finance.settings.expenseLimitHelp')} {t('finance.settings.advanceLimitHelp')}{' '}
        {t('finance.settings.reorderLimitHelp')}
      </p>
      <div className="md:col-span-2">
        <CheckField
          label={t('finance.settings.selfApproval')}
          checked={self}
          onChange={(e) => setSelf(e.target.checked)}
        />
      </div>
      <div className="text-sm text-muted-foreground md:col-span-2">
        {t('finance.settings.discountLimit')}: {settings.discount_limit_percent ?? '—'} ·{' '}
        {t('finance.settings.refundLimit')}: {settings.refund_limit_amount ?? '—'}
      </div>
      <div className="flex items-center gap-3 md:col-span-2">
        <Button type="submit" disabled={save.busy}>
          {t('finance.common.save')}
        </Button>
        {save.done ? <span role="status">{t('finance.common.saved')}</span> : null}
      </div>
      <div className="md:col-span-2">
        <FormError error={save.failure} />
      </div>
    </form>
  )
}

function BranchForm({ org, branch, onSaved }: { org: string; branch: BranchFinance; onSaved: () => void }) {
  const { t } = useFin()
  const [day, setDay] = useState(branch.payroll_processing_day?.toString() ?? '')
  const [limit, setLimit] = useState(branch.manager_expense_limit ?? '')
  const [discount, setDiscount] = useState(branch.discount_limit_percent ?? '')
  const [refund, setRefund] = useState(branch.refund_limit_amount ?? '')
  const save = useAction()
  const effective = (value: string | number | null) => (value === null ? '—' : String(value))
  return (
    <CardRow>
      <form
        className="grid w-full gap-3 md:grid-cols-5 md:items-end"
        onSubmit={(event) => {
          event.preventDefault()
          void save.run(async () => {
            await financeApi.saveBranchSettings(org, branch.branch_id, {
              payroll_processing_day: day ? Number(day) : null,
              manager_expense_limit: blank(limit),
              discount_limit_percent: blank(discount),
              refund_limit_amount: blank(refund),
            })
            onSaved()
          })
        }}
      >
        <div className="font-medium md:col-span-5">{branch.branch_name}</div>
        <FormField
          label={t('finance.settings.payrollDay')}
          type="number"
          min={1}
          max={28}
          value={day}
          onChange={(e) => setDay(e.target.value)}
          placeholder={t('finance.settings.inherit')}
        />
        <FormField
          label={t('finance.settings.expenseLimit')}
          inputMode="decimal"
          value={limit}
          onChange={(e) => setLimit(e.target.value)}
          placeholder={t('finance.settings.inherit')}
        />
        <FormField
          label={t('finance.settings.discountLimit')}
          inputMode="decimal"
          value={discount}
          onChange={(e) => setDiscount(e.target.value)}
          placeholder={t('finance.settings.inherit')}
        />
        <FormField
          label={t('finance.settings.refundLimit')}
          inputMode="decimal"
          value={refund}
          onChange={(e) => setRefund(e.target.value)}
          placeholder={t('finance.settings.inherit')}
        />
        <Button type="submit" variant="outline" disabled={save.busy}>
          {t('finance.settings.saveBranch')}
        </Button>
        <p className="text-xs text-muted-foreground md:col-span-5">
          {t('finance.settings.effective')}: {t('finance.settings.payrollDay')}{' '}
          {effective(branch.effective_payroll_processing_day)} · {t('finance.settings.expenseLimit')}{' '}
          {effective(branch.effective_manager_expense_limit)} · {t('finance.settings.discountLimit')}{' '}
          {effective(branch.effective_discount_limit_percent)} · {t('finance.settings.refundLimit')}{' '}
          {effective(branch.effective_refund_limit_amount)}
        </p>
        <div className="md:col-span-5">
          <FormError error={save.failure} />
        </div>
      </form>
    </CardRow>
  )
}
