import { UserPlus, Users } from 'lucide-react'
import { useState } from 'react'
import { useAcc, type AccKey } from '@/components/access/useAcc'
import { DataBoundary } from '@/components/DataBoundary'
import { SelectField } from '@/components/forms/SelectField'
import { FormField } from '@/components/forms/FormField'
import { PageHeader } from '@/components/inventory/ui'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Initial } from '@/components/ui/initial'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { accessApi } from '@/services/accessService'
import { AddAccessSheet } from './AddAccessSheet'
import { UserDetailSheet } from './UserDetailSheet'

/**
 * Users & access. The Owner sees everyone; a Manager who holds Staff administration sees only the Staff logins of the
 * branches they administer. The list, every action and every refusal come from the server.
 */
export function UsersAccessPage() {
  const { t } = useAcc()
  useDocumentTitle('access.nav.title')
  const { current } = useOrganization()
  const { branches } = useBranch()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const isOwner = permissions.can(Perm.USER_MANAGE)
  const [q, setQ] = useState('')
  const [role, setRole] = useState('')
  const [branchId, setBranchId] = useState('')
  const [status, setStatus] = useState('')
  const [openUser, setOpenUser] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)

  const roles = useResource((signal) => accessApi.roles(org, signal), [org], !!org)
  const list = useResource(
    (signal) =>
      accessApi.users(
        org,
        {
          ...(q.trim() ? { q: q.trim() } : {}),
          ...(role ? { role } : {}),
          ...(branchId ? { branch_id: branchId } : {}),
          ...(status ? { status } : {}),
        },
        signal,
      ),
    [org, q, role, branchId, status],
    !!org,
  )

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeader
          title={t(isOwner ? 'access.list.titleOwner' : 'access.list.titleManager')}
          description={t(isOwner ? 'access.list.descriptionOwner' : 'access.list.descriptionManager')}
        />
        <Button onClick={() => setAdding(true)} disabled={!roles.data}>
          <UserPlus className="size-4" aria-hidden="true" />
          {t('access.list.add')}
        </Button>
      </div>

      <div
        className="grid gap-3 rounded-2xl border bg-card p-4 shadow-card sm:grid-cols-2 lg:grid-cols-4"
        role="search"
      >
        <FormField label={t('access.list.search')} value={q} onChange={(event) => setQ(event.target.value)} />
        <SelectField label={t('access.list.role')} value={role} onChange={(event) => setRole(event.target.value)}>
          <option value="">{t('access.list.anyRole')}</option>
          {(roles.data ?? [])
            .filter((r) => r.kind !== 'delegation')
            .map((r) => (
              <option key={r.key} value={r.key}>
                {r.label}
              </option>
            ))}
        </SelectField>
        <SelectField
          label={t('access.list.branch')}
          value={branchId}
          onChange={(event) => setBranchId(event.target.value)}
        >
          <option value="">{t('access.list.anyBranch')}</option>
          {branches.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </SelectField>
        <SelectField label={t('access.list.status')} value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">{t('access.list.anyStatus')}</option>
          {(['active', 'suspended', 'revoked'] as const).map((s) => (
            <option key={s} value={s}>
              {t(`access.status.${s}` as AccKey)}
            </option>
          ))}
        </SelectField>
      </div>

      <DataBoundary
        resource={list}
        isEmpty={(data) => data.items.length === 0}
        emptyIcon={Users}
        emptyTitle={t(isOwner ? 'access.list.empty' : 'access.list.emptyManager')}
        loadFailed={t('access.list.loadFailed')}
      >
        {(data) => (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              {data.total} {t('access.list.total')}
            </p>
            <ul className="space-y-2">
              {data.items.map((u) => (
                <li
                  key={u.profile_id}
                  className="reveal lift flex flex-wrap items-start justify-between gap-3 rounded-2xl border bg-card p-4 shadow-card"
                >
                  <Initial name={u.full_name ?? u.email} />
                  <div className="min-w-0 flex-1 basis-56">
                    <div className="break-words font-medium">
                      {u.full_name ?? u.email}
                      {u.is_self ? (
                        <span className="ml-2 text-xs text-muted-foreground">({t('access.common.you')})</span>
                      ) : null}
                    </div>
                    <div className="break-all text-xs text-muted-foreground">{u.email}</div>
                  </div>
                  <ul className="min-w-0 flex-1 basis-48 space-y-0.5 text-sm" aria-label={t('access.list.access')}>
                    {u.memberships
                      .filter((m) => m.status !== 'revoked' || u.memberships.every((x) => x.status === 'revoked'))
                      .map((m) => (
                        <li key={m.id}>
                          {m.role_label}
                          <span className="text-muted-foreground">
                            {' '}
                            · {m.branch_name ?? t('access.common.organizationWide')}
                          </span>
                        </li>
                      ))}
                  </ul>
                  <div className="flex items-center gap-2">
                    <Badge
                      variant={
                        u.summary_status === 'active'
                          ? 'default'
                          : u.summary_status === 'revoked'
                            ? 'destructive'
                            : 'secondary'
                      }
                    >
                      {t(`access.status.${u.summary_status}` as AccKey)}
                    </Badge>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setOpenUser(u.profile_id)}
                      aria-label={`${t('access.list.open')} ${u.full_name ?? u.email ?? ''}`}
                    >
                      {t('access.list.open')}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </DataBoundary>

      {adding && roles.data ? (
        <AddAccessSheet
          organizationId={org}
          roles={roles.data}
          onClose={() => setAdding(false)}
          onSaved={(profileId) => {
            setAdding(false)
            list.reload()
            setOpenUser(profileId)
          }}
        />
      ) : null}
      {openUser ? (
        <UserDetailSheet
          organizationId={org}
          userId={openUser}
          onClose={() => setOpenUser(null)}
          onChanged={() => list.reload()}
        />
      ) : null}
    </section>
  )
}
