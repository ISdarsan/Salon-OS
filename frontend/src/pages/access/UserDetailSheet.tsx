import { useState } from 'react'
import { ConfirmDialog } from '@/components/access/ConfirmDialog'
import { useAcc, type AccKey } from '@/components/access/useAcc'
import { useAction } from '@/components/inventory/useAction'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { accessApi } from '@/services/accessService'
import type { AccessMembership, HistoryItem } from '@/types/access'

type Verb = 'suspend' | 'reactivate' | 'revoke'

interface Pending {
  title: string
  body: string
  confirm: string
  destructive: boolean
  run: () => Promise<unknown>
}

interface Props {
  organizationId: string
  userId: string
  onClose: () => void
  onChanged: () => void
}

const statusTone: Record<string, 'default' | 'secondary' | 'destructive' | 'outline'> = {
  active: 'default',
  suspended: 'secondary',
  revoked: 'destructive',
  mixed: 'outline',
}

function describe(item: HistoryItem, t: ReturnType<typeof useAcc>['t']): string {
  const parts = [item.action.replace('access.', '').replace('_', ' ')]
  if (item.role_after)
    parts.push(
      item.role_before && item.role_before !== item.role_after
        ? `${item.role_before} → ${item.role_after}`
        : item.role_after,
    )
  if (item.status_before && item.status_after && item.status_before !== item.status_after)
    parts.push(`${item.status_before} → ${item.status_after}`)
  parts.push(`${t('access.detail.historyBy')} ${item.actor_name ?? t('access.detail.historyOperator')}`)
  return parts.join(' · ')
}

/** One person: their access, status actions, Staff-administration delegation (Owner) and access history (Owner). */
export function UserDetailSheet({ organizationId, userId, onClose, onChanged }: Props) {
  const { t } = useAcc()
  const permissions = usePermissions()
  const isOwner = permissions.can(Perm.USER_MANAGE)
  const person = useResource((signal) => accessApi.user(organizationId, userId, signal), [organizationId, userId])
  const history = useResource(
    (signal) => accessApi.history(organizationId, userId, signal),
    [organizationId, userId],
    isOwner,
  )
  const [pending, setPending] = useState<Pending | null>(null)
  const action = useAction()

  const data = person.data
  const name = data?.full_name ?? data?.email ?? ''

  const ask = (p: Pending) => {
    action.reset()
    setPending(p)
  }
  const done = () => {
    setPending(null)
    person.reload()
    history.reload()
    onChanged()
  }
  const may = (m: AccessMembership) =>
    isOwner ||
    (m.kind === 'business' &&
      m.role_key === 'staff' &&
      m.branch_id !== null &&
      permissions.can(Perm.USER_MANAGE_STAFF, m.branch_id))

  const verbLabel = (v: Verb): AccKey =>
    v === 'suspend'
      ? 'access.detail.suspendOne'
      : v === 'reactivate'
        ? 'access.detail.reactivateOne'
        : 'access.detail.revokeOne'
  const oneBody = (v: Verb): AccKey =>
    v === 'suspend'
      ? 'access.confirm.suspendOneBody'
      : v === 'reactivate'
        ? 'access.confirm.reactivateOneBody'
        : 'access.confirm.revokeOneBody'
  const oneTitle = (v: Verb): AccKey =>
    v === 'suspend'
      ? 'access.confirm.suspendTitle'
      : v === 'reactivate'
        ? 'access.confirm.reactivateTitle'
        : 'access.confirm.revokeTitle'

  const askMembership = (m: AccessMembership, verb: Verb) =>
    ask({
      title: t(oneTitle(verb)),
      body: t(oneBody(verb), { role: m.role_label, name }),
      confirm: t(verbLabel(verb)),
      destructive: verb === 'revoke',
      run: () => accessApi.changeMembership(organizationId, m.id, verb),
    })
  const askPerson = (verb: Verb) =>
    ask({
      title: t(oneTitle(verb)),
      body: t(
        verb === 'suspend'
          ? 'access.confirm.suspendBody'
          : verb === 'reactivate'
            ? 'access.confirm.reactivateBody'
            : 'access.confirm.revokeBody',
        { name },
      ),
      confirm: t(
        verb === 'suspend'
          ? 'access.detail.suspendAll'
          : verb === 'reactivate'
            ? 'access.detail.reactivateAll'
            : 'access.detail.revokeAll',
      ),
      destructive: verb === 'revoke',
      run: () => accessApi.changeUser(organizationId, userId, verb),
    })

  const delegationFor = (m: AccessMembership) =>
    data?.memberships.find((x) => x.kind === 'delegation' && x.branch_id === m.branch_id && x.status === 'active') ??
    null
  // A delegation can only be switched back on while the Manager access it belongs to is active (the server enforces it).
  const parentActive = (m: AccessMembership) =>
    m.kind !== 'delegation' ||
    (data?.memberships ?? []).some(
      (x) => x.role_key === 'branch_manager' && x.branch_id === m.branch_id && x.status === 'active',
    )
  const askDelegation = (m: AccessMembership, grant: boolean) =>
    ask({
      title: t(grant ? 'access.confirm.delegationGrantTitle' : 'access.confirm.delegationRevokeTitle'),
      body: t(grant ? 'access.confirm.delegationGrantBody' : 'access.confirm.delegationRevokeBody', {
        name,
        branch: m.branch_name ?? '',
      }),
      confirm: t(grant ? 'access.detail.delegationGrant' : 'access.detail.delegationRevoke'),
      destructive: !grant,
      run: () =>
        grant
          ? accessApi.grantDelegation(organizationId, { user_id: userId, branch_id: m.branch_id ?? '' })
          : accessApi.revokeDelegation(organizationId, { user_id: userId, branch_id: m.branch_id ?? '' }),
    })

  const managerMemberships = (data?.memberships ?? []).filter(
    (m) => m.role_key === 'branch_manager' && m.status === 'active' && m.branch_id,
  )
  const anyActive = (data?.memberships ?? []).some((m) => m.status === 'active')
  const anySuspended = (data?.memberships ?? []).some((m) => m.status === 'suspended')
  const anyRevocable = (data?.memberships ?? []).some((m) => m.status !== 'revoked')

  return (
    <>
      <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
          <SheetHeader>
            <SheetTitle>{data ? name : t('access.common.loading')}</SheetTitle>
            <SheetDescription>{data?.email ?? ''}</SheetDescription>
          </SheetHeader>
          <div className="space-y-6 p-4">
            {person.loading ? <p role="status">{t('access.common.loading')}</p> : null}
            {person.error ? (
              <p role="alert" className="text-sm text-destructive">
                {t('access.list.loadFailed')}{' '}
                <Button variant="link" size="sm" onClick={person.reload}>
                  {t('access.common.retry')}
                </Button>
              </p>
            ) : null}
            {data ? (
              <>
                {data.is_self ? (
                  <p className="rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
                    {t('access.detail.person_self')}
                  </p>
                ) : null}
                <section aria-labelledby="acc-memberships" className="space-y-3">
                  <h3 id="acc-memberships" className="text-sm font-semibold">
                    {t('access.detail.memberships')}
                  </h3>
                  <ul className="divide-y rounded-lg border">
                    {data.memberships.map((m) => (
                      <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                        <div className="space-y-1">
                          <div className="text-sm font-medium">{m.role_label}</div>
                          <div className="text-xs text-muted-foreground">
                            {m.branch_name ?? t('access.common.organizationWide')}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant={statusTone[m.status] ?? 'outline'}>
                            {t(`access.status.${m.status}` as AccKey)}
                          </Badge>
                          {!data.is_self && may(m) && m.status === 'active' ? (
                            <Button size="sm" variant="outline" onClick={() => askMembership(m, 'suspend')}>
                              {t('access.detail.suspendOne')}
                            </Button>
                          ) : null}
                          {!data.is_self && may(m) && m.status === 'suspended' && parentActive(m) ? (
                            <Button size="sm" variant="outline" onClick={() => askMembership(m, 'reactivate')}>
                              {t('access.detail.reactivateOne')}
                            </Button>
                          ) : null}
                          {!data.is_self && may(m) && m.status !== 'revoked' ? (
                            <Button size="sm" variant="ghost" onClick={() => askMembership(m, 'revoke')}>
                              {t('access.detail.revokeOne')}
                            </Button>
                          ) : null}
                        </div>
                      </li>
                    ))}
                  </ul>
                  {!data.is_self && isOwner ? (
                    <div className="flex flex-wrap gap-2">
                      {anyActive ? (
                        <Button variant="outline" onClick={() => askPerson('suspend')}>
                          {t('access.detail.suspendAll')}
                        </Button>
                      ) : null}
                      {anySuspended ? (
                        <Button variant="outline" onClick={() => askPerson('reactivate')}>
                          {t('access.detail.reactivateAll')}
                        </Button>
                      ) : null}
                      {anyRevocable ? (
                        <Button variant="destructive" onClick={() => askPerson('revoke')}>
                          {t('access.detail.revokeAll')}
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                  <p className="text-xs text-muted-foreground">{t('access.detail.sessionNote')}</p>
                </section>
                <section aria-labelledby="acc-staffrec" className="space-y-1">
                  <h3 id="acc-staffrec" className="text-sm font-semibold">
                    {t('access.detail.staffRecord')}
                  </h3>
                  <p className="text-sm text-muted-foreground">
                    {data.staff_member_id ? t('access.detail.hasStaffRecord') : t('access.detail.noStaffRecord')}
                  </p>
                  <p className="text-xs text-muted-foreground">{t('access.detail.staffRecordNote')}</p>
                </section>
                {isOwner && managerMemberships.length > 0 ? (
                  <section aria-labelledby="acc-delegation" className="space-y-3">
                    <h3 id="acc-delegation" className="text-sm font-semibold">
                      {t('access.detail.delegation')}
                    </h3>
                    <p className="text-xs text-muted-foreground">{t('access.detail.delegationHelp')}</p>
                    <ul className="divide-y rounded-lg border">
                      {managerMemberships.map((m) => {
                        const delegated = delegationFor(m)
                        return (
                          <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                            <span className="text-sm">
                              {m.branch_name} ·{' '}
                              <span className="text-muted-foreground">
                                {delegated ? t('access.detail.delegationActive') : t('access.detail.delegationNone')}
                              </span>
                            </span>
                            <Button size="sm" variant="outline" onClick={() => askDelegation(m, !delegated)}>
                              {delegated ? t('access.detail.delegationRevoke') : t('access.detail.delegationGrant')}
                            </Button>
                          </li>
                        )
                      })}
                    </ul>
                  </section>
                ) : null}
                <section aria-labelledby="acc-history" className="space-y-2">
                  <h3 id="acc-history" className="text-sm font-semibold">
                    {t('access.detail.history')}
                  </h3>
                  {!isOwner ? (
                    <p className="text-sm text-muted-foreground">{t('access.detail.historyOwnerOnly')}</p>
                  ) : history.loading ? (
                    <p role="status" className="text-sm text-muted-foreground">
                      {t('access.common.loading')}
                    </p>
                  ) : history.error ? (
                    <p role="alert" className="text-sm text-destructive">
                      {t('access.list.loadFailed')}
                    </p>
                  ) : (history.data ?? []).length === 0 ? (
                    <p className="text-sm text-muted-foreground">{t('access.detail.noHistory')}</p>
                  ) : (
                    <ol className="space-y-2">
                      {(history.data ?? []).map((item, index) => (
                        <li
                          key={`${item.occurred_at}-${index}`}
                          className="rounded-lg bg-muted/40 p-2 ring-1 ring-border text-xs"
                        >
                          <div className="text-muted-foreground">{new Date(item.occurred_at).toLocaleString()}</div>
                          <div>{describe(item, t)}</div>
                        </li>
                      ))}
                    </ol>
                  )}
                </section>
              </>
            ) : null}
          </div>
          <ConfirmDialog
            open={pending !== null}
            title={pending?.title ?? ''}
            body={<p>{pending?.body}</p>}
            confirmLabel={pending?.confirm ?? t('access.confirm.confirm')}
            workingLabel={t('access.confirm.working')}
            cancelLabel={t('access.common.cancel')}
            busy={action.busy}
            error={action.failure}
            destructive={pending?.destructive ?? false}
            onCancel={() => setPending(null)}
            onConfirm={() => {
              if (!pending) return
              void action.run(pending.run).then((ok) => {
                if (ok) done()
              })
            }}
          />
        </SheetContent>
      </Sheet>
    </>
  )
}
