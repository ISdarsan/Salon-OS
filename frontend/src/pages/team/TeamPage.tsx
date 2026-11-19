import { Users } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { FormError } from '@/components/FormError'
import { Pager } from '@/components/Pager'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { catalogueApi, staffApi } from '@/services/phase3Service'
import type { StaffMember } from '@/types/api'
import { StaffSheet } from './StaffSheet'

const PAGE_SIZE = 25

/** Staff the signed-in user may see: organization-wide for owners, per branch for branch roles. */
export function TeamPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.team')
  const { current } = useOrganization()
  const { branches, selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const organizationId = current?.id ?? ''
  const canManage = permissions.can(Perm.STAFF_MANAGE) || permissions.canAnywhere(Perm.USER_MANAGE_STAFF)

  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<StaffMember | 'new' | null>(null)
  const [newDesignation, setNewDesignation] = useState('')
  const [designationFailure, setDesignationFailure] = useState<unknown>(null)

  const designations = useResource(
    (signal) => staffApi.designations(organizationId, signal),
    [organizationId],
    !!organizationId,
  )
  const services = useResource(
    (signal) => catalogueApi.services(organizationId, { status: 'active', limit: 200 }, signal),
    [organizationId],
    !!organizationId && canManage,
  )
  const staff = useResource(
    (signal) =>
      staffApi.list(
        organizationId,
        { q: query.trim() || undefined, branch_id: selectedBranchId ?? undefined, limit: PAGE_SIZE, offset },
        signal,
      ),
    [organizationId, query, selectedBranchId, offset],
    !!organizationId,
  )

  const designationName = (id: string | null) =>
    designations.data?.find((d) => d.id === id)?.name ?? t('actions.notSet')
  const branchNames = (ids: string[]) =>
    ids
      .map((id) => branches.find((b) => b.id === id)?.name)
      .filter(Boolean)
      .join(', ') || t('actions.notSet')

  const addDesignation = async (event: FormEvent) => {
    event.preventDefault()
    if (!newDesignation.trim()) return
    setDesignationFailure(null)
    try {
      await staffApi.createDesignation(organizationId, newDesignation.trim())
      setNewDesignation('')
      designations.reload()
    } catch (error) {
      setDesignationFailure(error)
    }
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">{t('team.title')}</h1>
          <p className="text-muted-foreground">{t('team.description')}</p>
        </div>
        {canManage ? <Button onClick={() => setSelected('new')}>{t('team.newStaff')}</Button> : null}
      </div>

      <div className="max-w-sm space-y-1.5">
        <label htmlFor="team-search" className="text-sm font-medium">
          {t('team.search')}
        </label>
        <Input
          id="team-search"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setOffset(0)
          }}
        />
      </div>

      {staff.loading ? (
        <div className="space-y-2" role="status" aria-label={t('common.loading')}>
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : staff.error ? (
        <ErrorScreen fullScreen={false} error={staff.error} description={t('team.loadFailed')} onRetry={staff.reload} />
      ) : !staff.data || staff.data.items.length === 0 ? (
        <EmptyState
          icon={Users}
          title={query ? t('team.noMatches') : t('team.emptyTitle')}
          description={query ? undefined : t('team.emptyDescription')}
        />
      ) : (
        <>
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-left text-sm">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  {(['name', 'designation', 'branches', 'skills', 'status'] as const).map((column) => (
                    <th key={column} scope="col" className="px-4 py-2 font-medium">
                      {t(`team.columns.${column}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {staff.data.items.map((member) => (
                  <tr key={member.id} className="border-b last:border-0">
                    <th scope="row" className="px-4 py-3 font-medium">
                      <button
                        type="button"
                        className="text-left underline-offset-4 hover:underline"
                        onClick={() => setSelected(member)}
                      >
                        {member.full_name}
                      </button>
                    </th>
                    <td className="px-4 py-3">{designationName(member.designation_id)}</td>
                    <td className="px-4 py-3">{branchNames(member.branch_ids)}</td>
                    <td className="px-4 py-3">{t('team.skillCount', { count: member.service_ids.length })}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={member.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager offset={offset} limit={PAGE_SIZE} total={staff.data.total} onChange={setOffset} />
        </>
      )}

      <section className="space-y-3 rounded-xl border p-4" aria-labelledby="designations-heading">
        <div>
          <h2 id="designations-heading" className="text-base font-medium">
            {t('team.designations')}
          </h2>
          <p className="text-sm text-muted-foreground">{t('team.designationsHelp')}</p>
        </div>
        <ul className="flex flex-wrap gap-2">
          {designations.data?.map((d) => (
            <li key={d.id} className="rounded-full border px-3 py-1 text-sm">
              {d.name}
            </li>
          ))}
        </ul>
        {canManage ? (
          <form className="flex max-w-sm items-end gap-2" onSubmit={(e) => void addDesignation(e)}>
            <div className="flex-1 space-y-1.5">
              <label htmlFor="new-designation" className="text-sm font-medium">
                {t('team.newDesignation')}
              </label>
              <Input id="new-designation" value={newDesignation} onChange={(e) => setNewDesignation(e.target.value)} />
            </div>
            <Button type="submit" variant="outline">
              {t('actions.add')}
            </Button>
          </form>
        ) : null}
        <FormError error={designationFailure} />
      </section>

      {selected ? (
        <StaffSheet
          key={selected === 'new' ? 'new' : selected.id}
          organizationId={organizationId}
          member={selected === 'new' ? null : selected}
          designations={designations.data ?? []}
          services={services.data?.items ?? []}
          onClose={() => setSelected(null)}
          onSaved={() => {
            setSelected(null)
            staff.reload()
          }}
        />
      ) : null}
    </section>
  )
}
