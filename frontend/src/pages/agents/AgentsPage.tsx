import { Bot } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { RiskChip, StatusChip, humanize } from '@/components/agents/parts'
import { AgentInputForm, useInputForm } from '@/components/agents/InputForm'
import { useAgt } from '@/components/agents/useAgt'
import { SelectField } from '@/components/forms/SelectField'
import { useAction } from '@/components/inventory/useAction'
import { PageHeader } from '@/components/inventory/ui'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { agentsApi, newIdempotencyKey } from '@/services/agentsService'
import type { AgentInfo, RunSummary } from '@/types/agents'
import { paths } from '@/routes/paths'
import type { AgtKey } from '@/components/agents/useAgt'

export const runPath = (id: string) => paths.agentRun.replace(':runId', id)

function AgentCard({
  agent,
  canConfigure,
  onChanged,
  org,
}: {
  agent: AgentInfo
  canConfigure: boolean
  onChanged: () => void
  org: string
}) {
  const { t } = useAgt()
  const action = useAction()
  const toggle = () =>
    void action
      .run(() => agentsApi.setEnabled(org, agent.key, !agent.enabled_for_organization))
      .then((ok) => ok && onChanged())
  return (
    <li className="reveal lift space-y-3 rounded-2xl border bg-card p-4 shadow-card" aria-label={agent.name}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-semibold">{agent.name}</h3>
          <p className="text-xs text-muted-foreground">{t('agents.common.version', { version: agent.version })}</p>
        </div>
        <Badge variant={agent.available ? 'default' : 'outline'}>
          {agent.available ? t('agents.card.enabled') : t('agents.common.unavailable')}
        </Badge>
      </div>
      <p className="text-sm">{agent.description}</p>
      {agent.unavailable_reason ? (
        <p role="status" className="text-sm text-muted-foreground">
          {t(`agents.reason.${agent.unavailable_reason}` as AgtKey)}
        </p>
      ) : null}
      <dl className="space-y-1 text-sm">
        {agent.allowed_tools.length ? (
          <div>
            <dt className="inline font-medium">{t('agents.card.allowedTools')}: </dt>
            <dd className="inline">{agent.allowed_tools.map(humanize).join(', ')}</dd>
          </div>
        ) : null}
        {agent.orchestrates.length ? (
          <div>
            <dt className="inline font-medium">{t('agents.card.orchestrates')}: </dt>
            <dd className="inline">{agent.orchestrates.map(humanize).join(', ')}</dd>
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          <dt className="font-medium">{t('agents.card.proposes')}:</dt>
          <dd className="flex flex-wrap gap-2">
            {agent.proposable_actions.length === 0 ? (
              <span className="text-muted-foreground">{t('agents.card.nothingProposed')}</span>
            ) : (
              agent.proposable_actions.map((a) => (
                <span key={a.key} className="inline-flex items-center gap-1">
                  {humanize(a.key)} <RiskChip risk={a.risk} />
                </span>
              ))
            )}
          </dd>
        </div>
      </dl>
      {canConfigure ? (
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            size="sm"
            variant={agent.enabled_for_organization ? 'outline' : 'default'}
            disabled={action.busy || !agent.enabled}
            onClick={toggle}
          >
            {t(agent.enabled_for_organization ? 'agents.card.disable' : 'agents.card.enable')}
          </Button>
          {action.failure ? (
            <span role="alert" className="text-sm text-destructive">
              {t('agents.card.enableFailed')}
            </span>
          ) : null}
        </div>
      ) : !agent.enabled_for_organization ? (
        <p className="text-xs text-muted-foreground">{t('agents.card.ownerOnly')}</p>
      ) : null}
    </li>
  )
}

function RunPanel({ agents, org, onStarted }: { agents: AgentInfo[]; org: string; onStarted: () => void }) {
  const { t } = useAgt()
  const navigate = useNavigate()
  const { selectedBranchId } = useBranch()
  const { can } = usePermissions()
  const usable = agents.filter((a) => a.available)
  const [key, setKey] = useState('')
  const agent = usable.find((a) => a.key === key) ?? null
  const form = useInputForm(agent?.input_schema ?? null)
  const action = useAction()
  const mayRun = selectedBranchId !== null && can(Perm.AGENT_RUN, selectedBranchId)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!agent || !selectedBranchId) return
    const input = form.validate()
    if (!input) return
    void action.run(async () => {
      // one key per click: a double click or a network retry returns the same run instead of starting two
      const created = await agentsApi.createRun(org, selectedBranchId, agent.key, input, newIdempotencyKey())
      const executed = created.status === 'pending' ? await agentsApi.execute(org, created.id) : created
      onStarted()
      void navigate(runPath(executed.id))
    })
  }

  return (
    <section className="space-y-3" aria-label={t('agents.run.title')}>
      <h2 className="text-lg font-semibold">{t('agents.run.title')}</h2>
      {!selectedBranchId ? (
        <p role="status" className="rounded-2xl border bg-card p-4 text-sm shadow-card">
          {t('agents.common.chooseBranch')}
        </p>
      ) : !mayRun ? (
        <p role="status" className="rounded-2xl border bg-card p-4 text-sm shadow-card">
          {t('agents.proposals.lacksRight')}
        </p>
      ) : (
        <form onSubmit={submit} noValidate className="space-y-4 rounded-2xl border bg-card p-4 shadow-card">
          <SelectField
            label={t('agents.run.agent')}
            value={key}
            onChange={(e) => {
              setKey(e.target.value)
              form.reset(usable.find((a) => a.key === e.target.value)?.input_schema ?? null)
              action.reset()
            }}
          >
            <option value="">{t('agents.run.chooseAgent')}</option>
            {usable.map((a) => (
              <option key={a.key} value={a.key}>
                {a.name}
              </option>
            ))}
          </SelectField>
          {agent ? (
            <AgentInputForm
              schema={agent.input_schema}
              values={form.values}
              errors={form.errors}
              onChange={form.setValues}
            />
          ) : null}
          <FormError error={action.failure} />
          <Button type="submit" disabled={!agent || action.busy}>
            {action.busy ? t('agents.run.starting') : t('agents.run.start')}
          </Button>
        </form>
      )}
    </section>
  )
}

function History({ runs }: { runs: RunSummary[] }) {
  const { t } = useAgt()
  if (runs.length === 0) return <p className="text-sm text-muted-foreground">{t('agents.run.historyEmpty')}</p>
  return (
    <ul className="space-y-2">
      {runs.map((r) => (
        <li
          key={r.id}
          className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border bg-card p-3 shadow-card"
        >
          <div className="min-w-0 space-y-0.5">
            <div className="flex items-center gap-2">
              <span className="font-medium">{humanize(r.agent_key)}</span>
              <StatusChip status={r.status} />
            </div>
            <p className="text-xs text-muted-foreground">
              {new Date(r.created_at).toLocaleString()}
              {r.parent_run_id ? ` · ${t('agents.run.parent', { id: r.parent_run_id.slice(0, 8) })}` : ''}
              {r.duration_ms !== null ? ` · ${t('agents.run.duration', { ms: r.duration_ms })}` : ''}
            </p>
          </div>
          <Link className="text-sm underline underline-offset-4" to={runPath(r.id)}>
            {t('agents.run.open')}
          </Link>
        </li>
      ))}
    </ul>
  )
}

/** Overview of the registered agents, the owner's enable/disable switch, a run form and the recent run history. */
export function AgentsPage() {
  const { t } = useAgt()
  useDocumentTitle('agents.nav.overview')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const { can } = usePermissions()
  const org = current?.id ?? ''
  const agents = useResource((signal) => agentsApi.list(org, signal), [org], !!org)
  const history = useResource(
    (signal) =>
      agentsApi.runs(org, selectedBranchId ? { branchId: selectedBranchId, limit: 10 } : { limit: 10 }, signal),
    [org, selectedBranchId],
    !!org,
  )
  return (
    <section className="space-y-6">
      <PageHeader title={t('agents.nav.overview')} description={t('agents.common.noRecommendationsNote')} />
      <DataBoundary
        resource={agents}
        isEmpty={(a) => a.length === 0}
        emptyIcon={Bot}
        emptyTitle={t('agents.common.none')}
        loadFailed={t('agents.common.loadFailed')}
      >
        {(list) => (
          <div className="space-y-6">
            {list.some((a) => a.kill_switch_active) ? (
              <p role="alert" className="rounded-2xl border border-destructive/40 bg-card p-4 text-sm shadow-card">
                {t('agents.card.killSwitch')}
              </p>
            ) : null}
            <RunPanel agents={list} org={org} onStarted={history.reload} />
            <section className="space-y-3">
              <ul className="grid gap-3 md:grid-cols-2">
                {list
                  .filter((a) => a.key !== 'runtime_probe')
                  .map((a) => (
                    <AgentCard
                      key={a.key}
                      agent={a}
                      org={org}
                      canConfigure={can(Perm.AGENT_CONFIGURE)}
                      onChanged={agents.reload}
                    />
                  ))}
              </ul>
            </section>
          </div>
        )}
      </DataBoundary>
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">{t('agents.run.historyTitle')}</h2>
        <DataBoundary
          resource={history}
          isEmpty={() => false}
          emptyTitle={t('agents.run.historyEmpty')}
          loadFailed={t('agents.common.loadFailed')}
        >
          {(page) => <History runs={page.items} />}
        </DataBoundary>
      </section>
    </section>
  )
}
