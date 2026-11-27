import { PageHeader } from '@/components/ui/page-header'
import { Building2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { Perm } from '@/lib/permissions'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useState } from 'react'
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
  const [hours, setHours] = useState<Array<{ weekday: number; is_open: boolean; opens_at: string | null; closes_at: string | null }>>([])
  const [readiness, setReadiness] = useState<Array<{ code: string; ok: boolean; detail: string }>>([])
  const [closures, setClosures] = useState<Array<{ id: string; starts_on: string; ends_on: string; kind: string; reason: string; status: string }>>([])

  const openBranch = async (branch: Branch) => {
    setEditing(branch)
    setMessage('')
    if (!current) return
    try {
      const [h, r, c] = await Promise.all([
        getBusinessHours(current.id, branch.id),
        getBranchReadiness(current.id, branch.id),
        listClosures(current.id, branch.id),
      ])
      const days = h.days.length
        ? h.days
        : Array.from({ length: 7 }, (_, weekday) => ({ weekday, is_open: false, opens_at: null, closes_at: null }))
      setHours(days)
      setReadiness(r.checks)
      setClosures(c)
    } catch (error) {
      setMessage(error instanceof Error ? error.message : t('common.error'))
    }
  }

  return (
    <section className="space-y-6">
      <PageHeader title={t('branches.title')} description={t('branches.description')} />
      {canManage ? (
        <div className="flex justify-end">
          <Button type="button" onClick={() => { setCreating(true); setEditing(null); setMessage('') }}>
            {t('branches.addBranch')}
          </Button>
        </div>
      ) : null}
      {message ? <p role="alert" className="text-sm text-destructive">{message}</p> : null}

      {canManage && creating ? (
        <form
          className="grid gap-3 rounded-xl border p-4 sm:grid-cols-2"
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
          <div className="sm:col-span-2 font-medium">{t('branches.addBranch')}</div>
          <div><Label htmlFor="branch-name">{t('branches.name')}</Label><Input id="branch-name" name="name" required /></div>
          <div><Label htmlFor="branch-code">{t('branches.code')}</Label><Input id="branch-code" name="branch_code" required pattern="[A-Za-z0-9][A-Za-z0-9_-]{0,39}" /></div>
          <div><Label htmlFor="branch-address">{t('branches.address')}</Label><Input id="branch-address" name="address" /></div>
          <div><Label htmlFor="branch-city">{t('branches.city')}</Label><Input id="branch-city" name="city" /></div>
          <div><Label htmlFor="branch-state">{t('branches.state')}</Label><Input id="branch-state" name="state" /></div>
          <div><Label htmlFor="branch-country">{t('branches.country')}</Label><Input id="branch-country" name="country" /></div>
          <div><Label htmlFor="branch-timezone">{t('branches.timezone')}</Label><Input id="branch-timezone" name="timezone" defaultValue="Asia/Kolkata" /></div>
          <div className="flex items-end gap-2"><Button type="submit" disabled={busy}>{t('common.save')}</Button><Button type="button" variant="outline" onClick={() => setCreating(false)}>{t('common.cancel')}</Button></div>
        </form>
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
                {canManage ? <th scope="col" className="px-4 py-2 font-medium">{t('branches.editBranch')}</th> : null}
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
                    {branch.status === 'active'
                      ? t('branches.status_active')
                      : branch.status === 'inactive'
                        ? t('branches.status_inactive')
                        : branch.status === 'archived'
                          ? t('branches.status_archived')
                          : branch.status}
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
        <div className="grid gap-4 rounded-xl border p-4">
          <form
            className="grid gap-3 sm:grid-cols-2"
            onSubmit={async (event) => {
              event.preventDefault()
              if (!current || !editing) return
              const data = new FormData(event.currentTarget)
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
            }}
          >
            <div className="sm:col-span-2 font-medium">{editing.name}</div>
            <div><Label htmlFor="edit-name">{t('branches.name')}</Label><Input id="edit-name" name="name" defaultValue={editing.name} required /></div>
            <div><Label htmlFor="edit-code">{t('branches.code')}</Label><Input id="edit-code" name="branch_code" defaultValue={editing.branch_code} required /></div>
            <div><Label htmlFor="edit-address">{t('branches.address')}</Label><Input id="edit-address" name="address" defaultValue={editing.address ?? ''} /></div>
            <div><Label htmlFor="edit-city">{t('branches.city')}</Label><Input id="edit-city" name="city" defaultValue={editing.city ?? ''} /></div>
            <div><Label htmlFor="edit-state">{t('branches.state')}</Label><Input id="edit-state" name="state" defaultValue={editing.state ?? ''} /></div>
            <div><Label htmlFor="edit-country">{t('branches.country')}</Label><Input id="edit-country" name="country" defaultValue={editing.country ?? ''} /></div>
            <div><Label htmlFor="edit-timezone">{t('branches.timezone')}</Label><Input id="edit-timezone" name="timezone" defaultValue={editing.timezone ?? 'Asia/Kolkata'} /></div>
            <div><Label htmlFor="edit-status">{t('branches.status')}</Label><select id="edit-status" name="status" defaultValue={editing.status} className="mt-1 h-10 w-full rounded-md border bg-background px-3"><option value="active">Active</option><option value="inactive">Inactive</option><option value="archived">Archived</option></select></div>
            <div className="flex items-end gap-2"><Button type="submit" disabled={busy}>{t('common.save')}</Button><Button type="button" variant="outline" onClick={() => setEditing(null)}>{t('common.cancel')}</Button></div>
          </form>

          <div className="space-y-3">
            <h2 className="font-medium">{t('branches.hours')}</h2>
            <div className="grid gap-2 sm:grid-cols-2">
              {hours.map((day, index) => (
                <div key={day.weekday} className="grid grid-cols-[1fr_5.5rem_5.5rem] items-center gap-2 rounded-lg border p-2">
                  <label className="flex items-center gap-2"><input type="checkbox" checked={day.is_open} onChange={(event) => setHours((rows) => rows.map((row, i) => i === index ? { ...row, is_open: event.target.checked, opens_at: event.target.checked ? (row.opens_at ?? '09:00') : null, closes_at: event.target.checked ? (row.closes_at ?? '18:00') : null } : row))} />{['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'][day.weekday]}</label>
                  <Input aria-label="Open" type="time" value={day.opens_at ?? ''} disabled={!day.is_open} onChange={(event) => setHours((rows) => rows.map((row, i) => i === index ? { ...row, opens_at: event.target.value } : row))} />
                  <Input aria-label="Close" type="time" value={day.closes_at ?? ''} disabled={!day.is_open} onChange={(event) => setHours((rows) => rows.map((row, i) => i === index ? { ...row, closes_at: event.target.value } : row))} />
                </div>
              ))}
            </div>
            {current ? <Button type="button" disabled={busy} onClick={async () => { setBusy(true); try { await setBusinessHours(current.id, editing.id, hours); setMessage(t('branches.updated')); } catch (error) { setMessage(error instanceof Error ? error.message : t('common.error')) } finally { setBusy(false) } }}>{t('common.save')}</Button> : null}
          </div>

          <div className="space-y-2">
            <h2 className="font-medium">{t('branches.readiness')}</h2>
            {readiness.map((check) => <p key={check.code} className={check.ok ? 'text-sm' : 'text-sm text-destructive'}>{check.ok ? '✓' : '!'} {check.detail}</p>)}
          </div>

          <div className="space-y-2">
            <h2 className="font-medium">{t('branches.closures')}</h2>
            {closures.length === 0 ? <p className="text-sm text-muted-foreground">No closures.</p> : closures.map((closure) => <p key={closure.id} className="text-sm">{closure.starts_on} – {closure.ends_on}: {closure.reason}</p>)}
            {current ? (
              <form className="grid gap-2 sm:grid-cols-4" onSubmit={async (event) => { event.preventDefault(); const data = new FormData(event.currentTarget); try { const created = await createClosure(current.id, editing.id, { starts_on: String(data.get('starts_on')), ends_on: String(data.get('ends_on')), kind: String(data.get('kind')) as 'holiday' | 'closure', reason: String(data.get('reason')) }); setClosures((rows) => [...rows, created]); } catch (error) { setMessage(error instanceof Error ? error.message : t('common.error')) } }}>
                <Input name="starts_on" type="date" required aria-label="Starts" />
                <Input name="ends_on" type="date" required aria-label="Ends" />
                <select name="kind" className="h-10 rounded-md border bg-background px-3" aria-label="Closure type"><option value="holiday">Holiday</option><option value="closure">Closure</option></select>
                <Input name="reason" required minLength={3} aria-label="Reason" placeholder="Reason" />
                <Button type="submit" className="sm:col-start-1">{t('common.save')}</Button>
              </form>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  )
}
