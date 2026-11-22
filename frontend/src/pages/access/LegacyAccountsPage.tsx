import { ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { useAcc } from '@/components/access/useAcc'
import { DataBoundary } from '@/components/DataBoundary'
import { CheckField } from '@/components/forms/CheckField'
import { FormError } from '@/components/FormError'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { accessApi } from '@/services/accessService'
import type { LegacyReport } from '@/types/access'

interface Choice {
  confirm: boolean
  accept: boolean
  branches: string[]
}

/**
 * Legacy Receptionist / Accountant accounts (Owner only). A dry run: nothing is chosen or changed for you. Each person
 * needs your explicit confirmation, an organization-wide account needs you to choose the branches, and the old access is
 * revoked (kept, never deleted) only when you press Apply.
 */
export function LegacyAccountsPage() {
  const { t } = useAcc()
  useDocumentTitle('access.nav.legacy')
  const { current } = useOrganization()
  const { branches } = useBranch()
  const org = current?.id ?? ''
  const report = useResource((signal) => accessApi.legacy(org, signal), [org], !!org)
  const [choices, setChoices] = useState<Record<string, Choice>>({})
  const [result, setResult] = useState<LegacyReport | null>(null)
  const apply = useAction()

  const choice = (id: string): Choice => choices[id] ?? { confirm: false, accept: false, branches: [] }
  const patch = (id: string, next: Partial<Choice>) => setChoices((c) => ({ ...c, [id]: { ...choice(id), ...next } }))
  const toggleBranch = (id: string, branch: string) => {
    const c = choice(id)
    patch(id, {
      branches: c.branches.includes(branch) ? c.branches.filter((b) => b !== branch) : [...c.branches, branch],
    })
  }

  const submit = (data: LegacyReport) => {
    const mappings = data.rows
      .filter((r) => r.convertible && r.status === 'active' && choice(r.membership_id).confirm)
      .map((r) => ({
        membership_id: r.membership_id,
        branch_ids: choice(r.membership_id).branches,
        confirm: true,
        accept_added_permissions: choice(r.membership_id).accept,
      }))
    void apply.run(async () => {
      const done = await accessApi.applyLegacy(org, mappings)
      setResult(done)
      setChoices({})
      report.reload()
    })
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('access.legacy.title')} description={t('access.legacy.description')} />
      <p role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
        {t('access.legacy.dryRunBanner')}
      </p>
      <DataBoundary
        resource={report}
        isEmpty={(data) => data.rows.length === 0}
        emptyIcon={ShieldCheck}
        emptyTitle={t('access.legacy.empty')}
        loadFailed={t('access.legacy.loadFailed')}
      >
        {(data) => {
          const ready = data.rows.filter(
            (r) => r.convertible && r.status === 'active' && choice(r.membership_id).confirm,
          )
          const incomplete =
            ready.some((r) => r.needs_branch_choice && choice(r.membership_id).branches.length === 0) ||
            ready.some((r) => r.permissions_added.length > 0 && !choice(r.membership_id).accept)
          return (
            <div className="space-y-4">
              <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-card">
                {data.rows.map((r) => {
                  const c = choice(r.membership_id)
                  const revoked = r.status === 'revoked'
                  const inactive = r.status !== 'active' || !r.convertible
                  return (
                    <li key={r.membership_id} className="grid gap-3 p-3 md:grid-cols-2">
                      <div className="min-w-0">
                        <div className="break-words font-medium">{r.full_name ?? r.email}</div>
                        <div className="break-all text-xs text-muted-foreground">{r.email}</div>
                        <div className="mt-2 text-sm">
                          {r.role_label}
                          <span className="text-muted-foreground">
                            {' '}
                            · {r.branch_name ?? t('access.common.organizationWide')}
                          </span>{' '}
                          <Badge variant={revoked ? 'destructive' : 'secondary'}>{r.status}</Badge>
                        </div>
                        <p className="mt-1 text-sm text-muted-foreground">{r.suggestion_note}</p>
                        {r.convertible && r.target_roles.length > 0 ? (
                          <dl className="mt-2 space-y-1 text-xs">
                            <div>
                              <dt className="inline font-medium">{t('access.legacy.becomes')}: </dt>
                              <dd className="inline">{r.target_roles.join(' + ')}</dd>
                            </div>
                            <div>
                              <dt className="inline font-medium">
                                {t('access.legacy.gained')} ({r.permissions_added.length}):{' '}
                              </dt>
                              <dd className="inline break-words">
                                {r.permissions_added.join(', ') || t('access.legacy.none')}
                              </dd>
                            </div>
                            <div>
                              <dt className="inline font-medium">
                                {t('access.legacy.lost')} ({r.permissions_lost.length}):{' '}
                              </dt>
                              <dd className="inline break-words">
                                {r.permissions_lost.join(', ') || t('access.legacy.none')}
                              </dd>
                            </div>
                          </dl>
                        ) : null}
                      </div>
                      <div className="min-w-0 space-y-2">
                        {revoked ? (
                          <span className="text-sm text-muted-foreground">{t('access.legacy.revokedRow')}</span>
                        ) : !r.convertible ? (
                          <span className="text-sm text-muted-foreground">{t('access.legacy.neverConverted')}</span>
                        ) : r.status !== 'active' ? null : r.needs_branch_choice ? (
                          <fieldset className="space-y-1">
                            <legend className="text-xs font-medium text-muted-foreground">
                              {t('access.legacy.branches')}
                            </legend>
                            {branches.map((b) => (
                              <CheckField
                                key={b.id}
                                label={b.name}
                                checked={c.branches.includes(b.id)}
                                onChange={() => toggleBranch(r.membership_id, b.id)}
                              />
                            ))}
                          </fieldset>
                        ) : (
                          <span className="text-sm">{r.branch_name}</span>
                        )}
                        {inactive ? null : (
                          <CheckField
                            label={t('access.legacy.confirmPerson')}
                            checked={c.confirm}
                            onChange={(event) => patch(r.membership_id, { confirm: event.target.checked })}
                          />
                        )}
                        {inactive || r.permissions_added.length === 0 ? null : (
                          <CheckField
                            label={t('access.legacy.acceptAdded')}
                            checked={c.accept}
                            onChange={(event) => patch(r.membership_id, { accept: event.target.checked })}
                          />
                        )}
                      </div>
                    </li>
                  )
                })}
              </ul>
              <FormError error={apply.failure} />
              {incomplete ? (
                <p role="status" className="text-sm text-destructive">
                  {t('access.legacy.chooseBranches')}
                </p>
              ) : null}
              <Button onClick={() => submit(data)} disabled={apply.busy || ready.length === 0 || incomplete}>
                {apply.busy ? t('access.legacy.applying') : t('access.legacy.apply')}
              </Button>
            </div>
          )
        }}
      </DataBoundary>
      {result ? (
        <section
          aria-labelledby="legacy-result"
          className="space-y-1 rounded-xl bg-muted/40 p-4 ring-1 ring-border text-sm"
        >
          <h2 id="legacy-result" className="font-semibold">
            {t('access.legacy.resultTitle')}
          </h2>
          <p>{t('access.legacy.resultCreated', { count: result.created_memberships })}</p>
          <p>{t('access.legacy.resultRevoked', { count: result.revoked_memberships })}</p>
          {result.skipped.length > 0 ? (
            <ul className="list-disc pl-5 text-muted-foreground">
              {result.skipped.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}
    </section>
  )
}
