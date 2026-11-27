import { Building2, CalendarOff, CircleAlert, CircleCheck } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/page-header'
import { Skeleton } from '@/components/ui/skeleton'
import { SectionHeading, Surface } from '@/components/ui/surface'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { Perm } from '@/lib/permissions'
import {
  createBranch,
  createClosure,
  getBranchReadiness,
  getBusinessHours,
  listClosures,
  setBusinessHours,
  updateBranch,
} from '@/services/sessionService'
import type { Branch } from '@/types/api'

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

type Hours = Array<{ weekday: number; is_open: boolean; opens_at: string | null; closes_at: string | null }>
type Closure = { id: string; starts_on: string; ends_on: string; kind: string; reason: string; status: string }

/** Branches the signed-in user may see, exactly as returned by the backend. */
export function BranchesPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.branches')
  const { branches, loadState, selectedBranchId, reload } = useBranch()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const canManage = !!current && permissions.canAnywhere(Perm.BRANCH_MANAGE)
  const [editing, setEditing] = useState<Branch | null>(null)
  const [creating, setCreating] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [status, setStatus] = useState<Branch['status']>('active')
  const [pendingSave, setPendingSave] = useState<FormData | null>(null)
  const [hours, setHours] = useState<Hours>([])
  const [readiness, setReadiness] = useState<Array<{ code: string; ok: boolean; detail: string }>>([])
  const [closures, setClosures] = useState<Closure[]>([])

  const openBranch = async (branch: Branch) => {
    setEditing(branch)
    setStatus(branch.status)
    setMessage('')
    if (!current) return
    try {
      const [h, r, c] = await Promise.all([
        getBusinessHours(current.id, branch.id),
        getBranchReadiness(current.id, branch.id),
        listClosures(current.id, branch.id),
      ])
      const days: Hours = h.days.length
        ? h.days
        : Array.from({ length: 7 }, (_, weekday) => ({ weekday, is_open: false, opens_at: null, closes_at: null }))
      setHours(days)
      setReadiness(r.checks)
      setClosures(c)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : t('common.error'))
    }
  }

  const saveBranch = async (data: FormData) => {
    if (!current || !editing) return
    setBusy(true)
    try {
      await updateBranch(current.id, editing.id, {
        name: String(data.get('name') ?? '').trim(),
        branch_code: String(data.get('branch_code') ?? '').trim(),
        address: String(data.get('address') ?? '').trim() || null,
        city: String(data.get('city') ?? '').trim() || null,
        state: String(data.get('state') ?? '').trim() || null,
        country: String(data.get('country') ?? '').trim() || null,
        timezone: String(data.get('timezone') ?? '').trim() || null,
        status: String(data.get('status') ?? editing.status) as Branch['status'],
      })
      setMessage(t('branches.updated'))
      reload()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : t('common.error'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="space-y-6">
      <PageHeader title={t('branches.title')} description={t('branches.description')} />
      {canManage ? (
        <div className="flex justify-end">
          <Button
            type="button"
            onClick={() => {
              setCreating(true)
              setEditing(null)
              setMessage('')
            }}
          >
            {t('branches.addBranch')}
          </Button>
        </div>
      ) : null}
      {message ? (
        <p role="alert" className="text-sm text-destructive">
          {message}
        </p>
      ) : null}

      {canManage && creating ? (
        <Surface title={t('branches.addBranch')}>
          <form
            className="grid gap-3 sm:grid-cols-2"
            onSubmit={async (event) => {
              event.preventDefault()
              if (!current) return
              const data = new FormData(event.currentTarget)
              const name = String(data.get('name') ?? '').trim()
              const branch_code = String(data.get('branch_code') ?? '').trim()
              if (!name || !branch_code) {
                setMessage(t('branches.requiredFields'))
                return
              }
              setBusy(true)
              try {
                await createBranch(current.id, {
                  name,
                  branch_code,
                  address: String(data.get('address') ?? '').trim() || undefined,
                  city: String(data.get('city') ?? '').trim() || undefined,
                  state: String(data.get('state') ?? '').trim() || undefined,
                  country: String(data.get('country') ?? '').trim() || undefined,
                  timezone: String(data.get('timezone') ?? 'Asia/Kolkata').trim(),
                })
                setCreating(false)
                setMessage(t('branches.created'))
                reload()
              } catch (error) {
                setMessage(error instanceof Error ? error.message : t('common.error'))
              } finally {
                setBusy(false)
              }
            }}
          >
            <FormField label={t('branches.name')} name="name" required />
            <FormField label={t('branches.code')} name="branch_code" required pattern="[A-Za-z0-9][A-Za-z0-9_-]{0,39}" />
            <FormField label={t('branches.address')} name="address" />
            <FormField label={t('branches.city')} name="city" />
            <FormField label={t('branches.state')} name="state" />
            <FormField label={t('branches.country')} name="country" />
            <FormField label={t('branches.timezone')} name="timezone" defaultValue="Asia/Kolkata" />
            <div className="flex items-end gap-2">
              <Button type="submit" disabled={busy}>
                {t('common.save')}
              </Button>
              <Button type="button" variant="outline" onClick={() => setCreating(false)}>
                {t('common.cancel')}
              </Button>
            </div>
          </form>
        </Surface>
      ) : null}

      {loadState === 'loading' || loadState === 'idle' ? (
        <div className="space-y-2" role="status" aria-label={t('common.loading')}>
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : loadState === 'error' ? (
        <ErrorScreen fullScreen={false} onRetry={reload} description={t('branchSwitcher.loadFailed')} />
      ) : branches.length === 0 ? (
        <EmptyState icon={Building2} title={t('branches.emptyTitle')} description={t('branches.emptyDescription')} />
      ) : (
        <div className="overflow-x-auto rounded-xl border">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-muted-foreground">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.title')}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.code')}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.city')}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.status')}
                </th>
                {canManage ? (
                  <th scope="col" className="px-4 py-2 font-medium">
                    {t('branches.editBranch')}
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {branches.map((branch) => (
                <tr key={branch.id} className="border-b last:border-0">
                  <th scope="row" className="px-4 py-3 font-medium">
                    {branch.name}
                    {branch.id === selectedBranchId ? (
                      <Badge variant="secondary" className="ml-2">
                        {t('branches.selected')}
                      </Badge>
                    ) : null}
                  </th>
                  <td className="px-4 py-3">{branch.branch_code}</td>
                  <td className="px-4 py-3">{branch.city ?? '—'}</td>
                  <td className="px-4 py-3">
                    <Badge variant={branch.status === 'active' ? 'success' : branch.status === 'inactive' ? 'warning' : 'outline'}>
                      {branch.status === 'active'
                        ? t('branches.status_active')
                        : branch.status === 'inactive'
                          ? t('branches.status_inactive')
                          : branch.status === 'archived'
                            ? t('branches.status_archived')
                            : branch.status}
                    </Badge>
                  </td>
                  {canManage ? (
                    <td className="px-4 py-3">
                      <Button type="button" variant="outline" size="sm" onClick={() => void openBranch(branch)}>
                        {t('branches.editBranch')}
                      </Button>
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {canManage && editing ? (
        <div className="grid gap-4">
          <Surface title={editing.name}>
            <form
              className="grid gap-3 sm:grid-cols-2"
              onSubmit={(event) => {
                event.preventDefault()
                const data = new FormData(event.currentTarget)
                if (status === 'archived' && editing.status !== 'archived') {
                  setPendingSave(data)
                  return
                }
                void saveBranch(data)
              }}
            >
              <FormField label={t('branches.name')} name="name" defaultValue={editing.name} required />
              <FormField label={t('branches.code')} name="branch_code" defaultValue={editing.branch_code} required />
              <FormField label={t('branches.address')} name="address" defaultValue={editing.address ?? ''} />
              <FormField label={t('branches.city')} name="city" defaultValue={editing.city ?? ''} />
              <FormField label={t('branches.state')} name="state" defaultValue={editing.state ?? ''} />
              <FormField label={t('branches.country')} name="country" defaultValue={editing.country ?? ''} />
              <FormField label={t('branches.timezone')} name="timezone" defaultValue={editing.timezone ?? 'Asia/Kolkata'} />
              <SelectField
                label={t('branches.status')}
                name="status"
                value={status}
                onChange={(event) => setStatus(event.target.value as Branch['status'])}
              >
                <option value="active">{t('branches.status_active')}</option>
                <option value="inactive">{t('branches.status_inactive')}</option>
                <option value="archived">{t('branches.status_archived')}</option>
              </SelectField>
              <div className="flex items-end gap-2">
                <Button type="submit" disabled={busy}>
                  {t('common.save')}
                </Button>
                <Button type="button" variant="outline" onClick={() => setEditing(null)}>
                  {t('common.cancel')}
                </Button>
              </div>
            </form>
          </Surface>

          {pendingSave ? (
            <ConfirmDialog
              title={t('branches.confirmArchiveTitle')}
              description={t('branches.confirmArchiveBody', { name: editing.name })}
              confirmLabel={t('branches.status_archived')}
              destructive
              onConfirm={() => saveBranch(pendingSave)}
              onClose={() => {
                setPendingSave(null)
                setStatus(editing.status)
              }}
            />
          ) : null}

          <Surface>
            <SectionHeading>{t('branches.hours')}</SectionHeading>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {hours.map((day, index) => (
                <div key={day.weekday} className="grid grid-cols-[1fr_5.5rem_5.5rem] items-center gap-2 rounded-lg border p-2">
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-4 rounded border-input accent-primary"
                      checked={day.is_open}
                      onChange={(event) =>
                        setHours((rows) =>
                          rows.map((row, i) =>
                            i === index
                              ? {
                                  ...row,
                                  is_open: event.target.checked,
                                  opens_at: event.target.checked ? (row.opens_at ?? '09:00') : null,
                                  closes_at: event.target.checked ? (row.closes_at ?? '18:00') : null,
                                }
                              : row,
                          ),
                        )
                      }
                    />
                    {WEEKDAYS[day.weekday]}
                  </label>
                  <Input
                    aria-label="Open"
                    type="time"
                    value={day.opens_at ?? ''}
                    disabled={!day.is_open}
                    onChange={(event) => setHours((rows) => rows.map((row, i) => (i === index ? { ...row, opens_at: event.target.value } : row)))}
                  />
                  <Input
                    aria-label="Close"
                    type="time"
                    value={day.closes_at ?? ''}
                    disabled={!day.is_open}
                    onChange={(event) => setHours((rows) => rows.map((row, i) => (i === index ? { ...row, closes_at: event.target.value } : row)))}
                  />
                </div>
              ))}
            </div>
            {current ? (
              <Button
                type="button"
                className="mt-3"
                disabled={busy}
                onClick={async () => {
                  setBusy(true)
                  try {
                    await setBusinessHours(current.id, editing.id, hours)
                    setMessage(t('branches.updated'))
                  } catch (error) {
                    setMessage(error instanceof Error ? error.message : t('common.error'))
                  } finally {
                    setBusy(false)
                  }
                }}
              >
                {t('common.save')}
              </Button>
            ) : null}
          </Surface>

          <Surface>
            <SectionHeading>{t('branches.readiness')}</SectionHeading>
            <ul className="mt-3 space-y-2">
              {readiness.map((check) => (
                <li key={check.code} className="flex items-start gap-2 text-sm">
                  {check.ok ? (
                    <CircleCheck className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
                  ) : (
                    <CircleAlert className="mt-0.5 size-4 shrink-0 text-[var(--copper)]" aria-hidden="true" />
                  )}
                  <span className={check.ok ? '' : 'text-[var(--copper)]'}>{check.detail}</span>
                </li>
              ))}
            </ul>
          </Surface>

          <Surface>
            <SectionHeading>{t('branches.closures')}</SectionHeading>
            {closures.length === 0 ? (
              <p className="mt-3 text-sm text-muted-foreground">{t('branches.noClosures')}</p>
            ) : (
              <ul className="mt-3 space-y-2">
                {closures.map((closure) => (
                  <li key={closure.id} className="flex items-center gap-2 text-sm">
                    <CalendarOff className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                    <span className="tabular-nums">
                      {closure.starts_on} – {closure.ends_on}
                    </span>
                    <Badge variant="outline">{closure.kind === 'holiday' ? t('branches.holiday') : t('branches.closure')}</Badge>
                    <span className="truncate text-muted-foreground">{closure.reason}</span>
                  </li>
                ))}
              </ul>
            )}
            {current ? (
              <form
                className="mt-3 grid gap-2 sm:grid-cols-4"
                onSubmit={async (event) => {
                  event.preventDefault()
                  const data = new FormData(event.currentTarget)
                  try {
                    const created = await createClosure(current.id, editing.id, {
                      starts_on: String(data.get('starts_on')),
                      ends_on: String(data.get('ends_on')),
                      kind: String(data.get('kind')) as 'holiday' | 'closure',
                      reason: String(data.get('reason')),
                    })
                    setClosures((rows) => [...rows, created])
                  } catch (error) {
                    setMessage(error instanceof Error ? error.message : t('common.error'))
                  }
                }}
              >
                <Input name="starts_on" type="date" required aria-label="Starts" />
                <Input name="ends_on" type="date" required aria-label="Ends" />
                <SelectField label={t('branches.closureType')} name="kind">
                  <option value="holiday">{t('branches.holiday')}</option>
                  <option value="closure">{t('branches.closure')}</option>
                </SelectField>
                <Input name="reason" required minLength={3} aria-label="Reason" placeholder={t('branches.reason')} />
                <Button type="submit" className="sm:col-start-1">
                  {t('common.save')}
                </Button>
              </form>
            ) : null}
          </Surface>
        </div>
      ) : null}
    </section>
  )
}
