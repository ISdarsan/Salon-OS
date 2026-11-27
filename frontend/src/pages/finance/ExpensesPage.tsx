import { FilterBar } from '@/components/ui/surface'
import { Receipt } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { BranchFilter, CardList, CardRow, Money, PaymentSheet, StateBadge } from '@/components/finance/shared'
import { METHODS, today } from '@/components/finance/values'
import { useFin, type FinKey } from '@/components/finance/useFin'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useSession } from '@/features/session/useSession'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { financeApi, saveBlob } from '@/services/financeService'
import type { Expense, ExpenseCategory, ExpenseStatus, PaymentMethod } from '@/types/finance'

const STATES: ExpenseStatus[] = ['DRAFT', 'SUBMITTED', 'VERIFIED', 'PAID', 'REJECTED', 'CANCELLED']

/** Branch expenses: record, submit, verify (Accountant), approve above the limit (Admin), pay. The server enforces every limit. */
export function ExpensesPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.expenses')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const { state } = useSession()
  const myProfileId = state.status === 'ready' ? state.me.profile.id : null
  const [branch, setBranch] = useState(selectedBranchId ?? '')
  const [status, setStatus] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [mine, setMine] = useState(false)
  const filters = { branch_id: branch, status, category_id: categoryId, date_from: from, date_to: to }
  const list = useResource(
    (signal) => financeApi.expenses(org, { ...filters, awaiting_my_decision: mine || undefined }, signal),
    [org, branch, status, categoryId, from, to, mine],
    !!org,
  )
  const categories = useResource((signal) => financeApi.categories(org, false, signal), [org], !!org)
  const policy = useResource((signal) => financeApi.settings(org, signal), [org], !!org)
  const allowSelf = policy.data?.organization.allow_self_approval ?? false
  const [editing, setEditing] = useState<Expense | 'new' | null>(null)
  const [rejecting, setRejecting] = useState<Expense | null>(null)
  const [paying, setPaying] = useState<Expense | null>(null)
  const act = useAction()
  const canCreate = !!selectedBranchId && permissions.can(Perm.EXPENSE_CREATE, selectedBranchId)
  const canDecideSomewhere =
    permissions.canAnywhere(Perm.EXPENSE_VERIFY) || permissions.canAnywhere(Perm.EXPENSE_APPROVE_ANY)

  const run = (work: () => Promise<unknown>) =>
    void act.run(async () => {
      await work()
      list.reload()
    })

  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.expenses.title')} description={t('finance.expenses.description')} />
      <div className="flex flex-wrap gap-2">
        {canCreate ? <Button onClick={() => setEditing('new')}>{t('finance.expenses.add')}</Button> : null}
        <Button
          variant="outline"
          onClick={() => void act.run(async () => saveBlob(await financeApi.expensesCsv(org, filters), 'expenses.csv'))}
        >
          {t('finance.common.export')}
        </Button>
      </div>
      <FilterBar className="lg:grid-cols-5">
        <BranchFilter value={branch} onChange={setBranch} />
        <SelectField label={t('finance.common.status')} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">—</option>
          {STATES.map((s) => (
            <option key={s} value={s}>
              {t(`finance.state.${s}` as FinKey)}
            </option>
          ))}
        </SelectField>
        <SelectField
          label={t('finance.expenses.category')}
          value={categoryId}
          onChange={(e) => setCategoryId(e.target.value)}
        >
          <option value="">—</option>
          {categories.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </SelectField>
        <FormField
          label={t('finance.expenses.from')}
          type="date"
          value={from}
          onChange={(e) => setFrom(e.target.value)}
        />
        <FormField label={t('finance.expenses.to')} type="date" value={to} onChange={(e) => setTo(e.target.value)} />
      </FilterBar>
      {canDecideSomewhere ? (
        <CheckField
          label={t('finance.expenses.awaitingMine')}
          checked={mine}
          onChange={(e) => setMine(e.target.checked)}
        />
      ) : null}
      <FormError error={act.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={Receipt}
        emptyTitle={t('finance.expenses.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(rows) => (
          <CardList>
            {rows.map((e) => {
              const isMine = e.created_by === myProfileId
              const decide =
                e.status === 'SUBMITTED' &&
                (!isMine || allowSelf) &&
                (permissions.can(Perm.EXPENSE_VERIFY, e.branch_id) ||
                  permissions.can(Perm.EXPENSE_APPROVE_ANY, e.branch_id))
              const waitingAdmin = e.status === 'VERIFIED' && e.approval_basis === 'needs_admin' && !e.admin_approved_by
              const canAdminApprove = waitingAdmin && !isMine && permissions.can(Perm.EXPENSE_APPROVE_ANY, e.branch_id)
              return (
                <CardRow key={e.id}>
                  <div className="min-w-0 flex-1 basis-56">
                    <div className="font-medium">{e.title}</div>
                    <div className="text-xs text-muted-foreground">
                      {e.expense_date} · {e.category_name}
                      {e.payee ? ` · ${e.payee}` : ''}
                      {e.receipt_reference ? ` · ${t('finance.expenses.receipt')}: ${e.receipt_reference}` : ''}
                    </div>
                    {waitingAdmin ? <div className="text-xs">{t('finance.expenses.waitingAdmin')}</div> : null}
                    {e.admin_approved_by ? (
                      <div className="text-xs text-muted-foreground">{t('finance.expenses.adminApproved')}</div>
                    ) : null}
                    {e.rejection_reason ? <div className="text-xs">{e.rejection_reason}</div> : null}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Money value={e.amount} />
                    <StateBadge state={e.status} />
                    {isMine && (e.status === 'DRAFT' || e.status === 'REJECTED') ? (
                      <Button size="sm" variant="outline" onClick={() => setEditing(e)}>
                        {t('finance.expenses.edit')}
                      </Button>
                    ) : null}
                    {isMine && e.status === 'DRAFT' ? (
                      <Button size="sm" onClick={() => run(() => financeApi.expenseAction(org, e.id, 'submit'))}>
                        {t('finance.expenses.submit')}
                      </Button>
                    ) : null}
                    {decide ? (
                      <>
                        <Button size="sm" onClick={() => run(() => financeApi.expenseAction(org, e.id, 'verify'))}>
                          {t('finance.expenses.verify')}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => setRejecting(e)}>
                          {t('finance.common.reject')}
                        </Button>
                      </>
                    ) : null}
                    {canAdminApprove ? (
                      <Button size="sm" onClick={() => run(() => financeApi.expenseAction(org, e.id, 'admin-approve'))}>
                        {t('finance.expenses.adminApprove')}
                      </Button>
                    ) : null}
                    {e.status === 'VERIFIED' && !waitingAdmin && permissions.can(Perm.EXPENSE_PAY, e.branch_id) ? (
                      <Button size="sm" onClick={() => setPaying(e)}>
                        {t('finance.common.recordPayment')}
                      </Button>
                    ) : null}
                    {isMine && (e.status === 'DRAFT' || e.status === 'SUBMITTED') ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => run(() => financeApi.expenseAction(org, e.id, 'cancel'))}
                      >
                        {t('finance.expenses.cancelExpense')}
                      </Button>
                    ) : null}
                  </div>
                </CardRow>
              )
            })}
          </CardList>
        )}
      </DataBoundary>
      {editing && categories.data ? (
        <ExpenseSheet
          org={org}
          branchId={selectedBranchId ?? ''}
          categories={categories.data}
          expense={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            list.reload()
          }}
        />
      ) : null}
      {rejecting ? (
        <ConfirmDialog
          title={t('finance.expenses.rejectTitle')}
          description={`${rejecting.title} · ₹${rejecting.amount}`}
          confirmLabel={t('finance.common.reject')}
          askReason
          reasonRequired
          reasonLabel={t('finance.common.reason')}
          destructive
          onConfirm={async (reason) => {
            await financeApi.rejectExpense(org, rejecting.id, reason)
            list.reload()
          }}
          onClose={() => setRejecting(null)}
        />
      ) : null}
      {paying ? (
        <PaymentSheet
          title={`${t('finance.common.recordPayment')}: ${paying.title}`}
          onSubmit={async (input) => {
            await financeApi.payExpense(org, paying.id, input)
            list.reload()
          }}
          onClose={() => setPaying(null)}
        />
      ) : null}
    </section>
  )
}

function ExpenseSheet({
  org,
  branchId,
  categories,
  expense,
  onClose,
  onSaved,
}: {
  org: string
  branchId: string
  categories: ExpenseCategory[]
  expense: Expense | null
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useFin()
  const [categoryId, setCategoryId] = useState(expense?.category_id ?? categories[0]?.id ?? '')
  const [title, setTitle] = useState(expense?.title ?? '')
  const [amount, setAmount] = useState(expense?.amount ?? '')
  const [date, setDate] = useState(expense?.expense_date ?? today())
  const [payee, setPayee] = useState(expense?.payee ?? '')
  const [method, setMethod] = useState<PaymentMethod | ''>(expense?.payment_method ?? '')
  const [reference, setReference] = useState(expense?.reference_number ?? '')
  const [receipt, setReceipt] = useState(expense?.receipt_reference ?? '')
  const [description, setDescription] = useState(expense?.description ?? '')
  const save = useAction()

  const fields = () => ({
    category_id: categoryId,
    title: title.trim(),
    amount,
    expense_date: date,
    payee: payee.trim() || null,
    payment_method: method || null,
    reference_number: reference.trim() || null,
    receipt_reference: receipt.trim() || null,
    description: description.trim() || null,
  })
  const submit = (event: FormEvent, andSubmit: boolean) => {
    event.preventDefault()
    void save.run(async () => {
      if (expense) {
        await financeApi.updateExpense(org, expense.id, fields())
        if (andSubmit) await financeApi.expenseAction(org, expense.id, 'submit')
      } else {
        await financeApi.createExpense(org, { ...fields(), branch_id: branchId, submit: andSubmit })
      }
      onSaved()
    })
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{expense ? t('finance.expenses.edit') : t('finance.expenses.add')}</SheetTitle>
          <SheetDescription>{t('finance.expenses.receiptHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-3 px-4 pb-4" onSubmit={(e) => submit(e, false)}>
          <SelectField
            label={t('finance.expenses.category')}
            value={categoryId}
            onChange={(e) => setCategoryId(e.target.value)}
            required
          >
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('finance.expenses.titleField')}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />
          <FormField
            label={t('finance.common.amount')}
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            required
          />
          <FormField
            label={t('finance.expenses.expenseDate')}
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            required
          />
          <FormField label={t('finance.expenses.payee')} value={payee} onChange={(e) => setPayee(e.target.value)} />
          <SelectField
            label={t('finance.common.paymentMethod')}
            value={method}
            onChange={(e) => setMethod(e.target.value as PaymentMethod | '')}
          >
            <option value="">—</option>
            {METHODS.map((m) => (
              <option key={m} value={m}>
                {t(`finance.method.${m}` as FinKey)}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('finance.expenses.reference')}
            value={reference}
            onChange={(e) => setReference(e.target.value)}
          />
          <FormField
            label={t('finance.expenses.receipt')}
            value={receipt}
            onChange={(e) => setReceipt(e.target.value)}
          />
          <FormField
            label={t('finance.expenses.description_')}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
          <FormError error={save.failure} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('finance.common.cancel')}
            </Button>
            <Button type="submit" variant="outline" disabled={save.busy || !title.trim() || !amount}>
              {t('finance.expenses.saveDraft')}
            </Button>
            <Button
              type="button"
              disabled={save.busy || !title.trim() || !amount}
              onClick={(e) => submit(e as unknown as FormEvent, true)}
            >
              {t('finance.expenses.saveSubmit')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}
