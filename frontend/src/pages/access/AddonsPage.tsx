import { ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useAcc } from '@/components/access/useAcc'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { accessApi } from '@/services/accessService'
import type { AccessUser, AddonOption } from '@/types/access'

/**
 * Technical permission add-ons (Owner only). They are NOT business roles: the business has Owner, Manager and Staff,
 * and an add-on adds a few permissions at ONE branch to a Staff or Manager membership the person already holds there.
 * The server enforces every rule (base membership, branch scope, Owner-only, lifecycle); this screen only collects the
 * choice and shows the dry run of the staged Manager reporting rollout.
 */
export function AddonsPage() {
  const { t } = useAcc()
  useDocumentTitle('access.nav.addons')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const addons = useResource((signal) => accessApi.addons(org, signal), [org], !!org)
  const users = useResource((signal) => accessApi.users(org, { limit: 200 }, signal), [org], !!org)
  const rollout = useResource((signal) => accessApi.managerReports(org, signal), [org], !!org)
  const [personId, setPersonId] = useState('')
  const [addonKey, setAddonKey] = useState('')
  const [branchId, setBranchId] = useState('')
  const [done, setDone] = useState<string | null>(null)
  const grant = useAction()
  const revoke = useAction()

  const reload = () => {
    users.reload()
    rollout.reload()
  }

  return (
    <section className="space-y-6">
      <PageHeader title={t('access.addons.title')} description={t('access.addons.description')} />

      <DataBoundary
        resource={addons}
        isEmpty={(data) => data.length === 0}
        emptyIcon={ShieldCheck}
        emptyTitle={t('access.addons.empty')}
        loadFailed={t('access.addons.loadFailed')}
      >
        {(catalogue: AddonOption[]) => (
          <div className="space-y-6">
            <ul className="grid gap-3 md:grid-cols-3" aria-label={t('access.addons.catalogue')}>
              {catalogue.map((a) => (
                <li key={a.key} className="reveal lift space-y-2 rounded-2xl border bg-card p-4 text-sm shadow-card">
                  <div className="font-medium">{a.label}</div>
                  <p className="text-muted-foreground">{a.description}</p>
                  <p className="text-xs">
                    {t('access.addons.needs', { role: a.base_role_key === 'staff' ? 'Staff' : 'Manager' })}
                  </p>
                  <p className="break-words text-xs text-muted-foreground">{a.permissions.join(', ')}</p>
                </li>
              ))}
            </ul>

            <DataBoundary
              resource={users}
              isEmpty={() => false}
              emptyIcon={ShieldCheck}
              emptyTitle=""
              loadFailed={t('access.addons.loadFailed')}
            >
              {(page) => {
                const people = page.items
                const addon = catalogue.find((a) => a.key === addonKey) ?? null
                const person = people.find((p: AccessUser) => p.profile_id === personId) ?? null
                const eligible =
                  person && addon
                    ? person.memberships.filter(
                        (m) => m.role_key === addon.base_role_key && m.status === 'active' && m.branch_id !== null,
                      )
                    : []
                const held = people.flatMap((p) =>
                  p.memberships
                    .filter((m) => m.kind === 'addon' && m.status !== 'revoked')
                    .map((m) => ({ person: p, membership: m })),
                )
                const submit = (event: FormEvent) => {
                  event.preventDefault()
                  void grant.run(async () => {
                    const result = await accessApi.grantAddon(org, {
                      user_id: personId,
                      branch_id: branchId,
                      addon_key: addonKey,
                    })
                    setDone(result.message)
                    reload()
                  })
                }
                return (
                  <div className="space-y-5">
                    <form
                      onSubmit={submit}
                      className="space-y-3 rounded-2xl border bg-card p-5 shadow-card"
                      aria-label={t('access.addons.grant')}
                    >
                      <h2 className="text-sm font-semibold">{t('access.addons.grant')}</h2>
                      <SelectField
                        label={t('access.addons.person')}
                        value={personId}
                        onChange={(event) => {
                          setPersonId(event.target.value)
                          setBranchId('')
                        }}
                      >
                        <option value="">{t('access.addons.choosePerson')}</option>
                        {people.map((p) => (
                          <option key={p.profile_id} value={p.profile_id}>
                            {p.full_name ?? p.email}
                          </option>
                        ))}
                      </SelectField>
                      <SelectField
                        label={t('access.addons.addon')}
                        value={addonKey}
                        onChange={(event) => {
                          setAddonKey(event.target.value)
                          setBranchId('')
                        }}
                      >
                        <option value="">{t('access.addons.chooseAddon')}</option>
                        {catalogue.map((a) => (
                          <option key={a.key} value={a.key}>
                            {a.label}
                          </option>
                        ))}
                      </SelectField>
                      <SelectField
                        label={t('access.addons.branch')}
                        value={branchId}
                        onChange={(event) => setBranchId(event.target.value)}
                      >
                        <option value="">{t('access.addons.chooseBranch')}</option>
                        {eligible.map((m) => (
                          <option key={m.id} value={m.branch_id ?? ''}>
                            {m.branch_name}
                          </option>
                        ))}
                      </SelectField>
                      {person && addon && eligible.length === 0 ? (
                        <p role="status" className="text-sm text-muted-foreground">
                          {t('access.addons.noBase', { role: addon.base_role_key === 'staff' ? 'Staff' : 'Manager' })}
                        </p>
                      ) : null}
                      <FormError error={grant.failure} />
                      <Button type="submit" disabled={grant.busy || !personId || !addonKey || !branchId}>
                        {grant.busy ? t('access.addons.granting') : t('access.addons.grantButton')}
                      </Button>
                      {done ? (
                        <p role="status" className="text-sm">
                          {done}
                        </p>
                      ) : null}
                    </form>

                    <section aria-labelledby="addons-held" className="space-y-2">
                      <h2 id="addons-held" className="text-sm font-semibold">
                        {t('access.addons.held')}
                      </h2>
                      {held.length === 0 ? (
                        <p className="text-sm text-muted-foreground">{t('access.addons.noneHeld')}</p>
                      ) : (
                        <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-card">
                          {held.map(({ person: p, membership: m }) => (
                            <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                              <span>
                                {p.full_name ?? p.email} · {m.role_label} · {m.branch_name}{' '}
                                <Badge variant="secondary">{m.status}</Badge>
                              </span>
                              <Button
                                variant="outline"
                                size="sm"
                                disabled={revoke.busy}
                                onClick={() =>
                                  void revoke.run(async () => {
                                    await accessApi.revokeAddon(org, {
                                      user_id: p.profile_id,
                                      branch_id: m.branch_id ?? '',
                                      addon_key: m.role_key,
                                    })
                                    reload()
                                  })
                                }
                              >
                                {t('access.addons.revoke')}
                              </Button>
                            </li>
                          ))}
                        </ul>
                      )}
                      <FormError error={revoke.failure} />
                    </section>
                  </div>
                )
              }}
            </DataBoundary>
          </div>
        )}
      </DataBoundary>

      <DataBoundary
        resource={rollout}
        isEmpty={() => false}
        emptyIcon={ShieldCheck}
        emptyTitle=""
        loadFailed={t('access.addons.loadFailed')}
      >
        {(state) => (
          <section aria-labelledby="addons-rollout" className="space-y-3">
            <h2 id="addons-rollout" className="text-sm font-semibold">
              {t('access.addons.rolloutTitle')}
            </h2>
            <p className="text-sm text-muted-foreground">{t('access.addons.rolloutHelp')}</p>
            <p role="status" className="rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
              {state.bundle_still_has_reports
                ? t('access.addons.rolloutStillHas', { permissions: state.permissions.join(', ') })
                : t('access.addons.rolloutDone')}{' '}
              {state.ready
                ? t('access.addons.rolloutReady')
                : t('access.addons.rolloutMissing', { count: state.missing })}
            </p>
            {state.rows.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('access.addons.rolloutNoManagers')}</p>
            ) : (
              <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-card">
                {state.rows.map((r) => (
                  <li
                    key={`${r.user_id}-${r.branch_id}`}
                    className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm"
                  >
                    <span>
                      {r.full_name ?? r.email} · {r.branch_name}
                    </span>
                    <Badge variant={r.has_addon ? 'secondary' : 'destructive'}>
                      {r.has_addon ? t('access.addons.hasAddon') : t('access.addons.lacksAddon')}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
      </DataBoundary>
    </section>
  )
}
