import { useParams, Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { LlmCallsList, ProposalCard, RunResultView, StatusChip, humanize } from '@/components/agents/parts'
import { useAgt, type AgtKey } from '@/components/agents/useAgt'
import { useAction } from '@/components/inventory/useAction'
import { PageHeader } from '@/components/inventory/ui'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { agentsApi } from '@/services/agentsService'
import type { Proposal, RunDetail } from '@/types/agents'
import { paths } from '@/routes/paths'

const LLM_ERRORS = ['llm_unavailable', 'llm_invalid_output', 'llm_blocked_by_policy', 'llm_disabled'] as const

function Run({ run, org, reload }: { run: RunDetail; org: string; reload: () => void }) {
  const { t } = useAgt()
  const action = useAction()
  const act = (work: () => Promise<unknown>) => void action.run(work).then((ok) => ok && reload())
  const decide = async (proposal: Proposal, approve: boolean, note: string | null) => {
    await agentsApi.decide(org, proposal.id, approve, note)
    reload()
  }
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <StatusChip status={run.status} />
        <span className="text-sm text-muted-foreground">
          {humanize(run.agent_key)} · {t('agents.common.version', { version: run.agent_version })}
          {run.parent_run_id ? ` · ${t('agents.run.parent', { id: run.parent_run_id.slice(0, 8) })}` : ''}
        </span>
        {run.status === 'pending' ? (
          <Button size="sm" disabled={action.busy} onClick={() => act(() => agentsApi.execute(org, run.id))}>
            {t('agents.detail.execute')}
          </Button>
        ) : null}
        {run.status === 'pending' ? (
          <Button
            size="sm"
            variant="outline"
            disabled={action.busy}
            onClick={() => act(() => agentsApi.cancel(org, run.id))}
          >
            {t('agents.detail.cancel')}
          </Button>
        ) : null}
        {run.status === 'failed' ? (
          <Button
            size="sm"
            variant="outline"
            disabled={action.busy}
            onClick={() => act(() => agentsApi.retry(org, run.id))}
          >
            {t('agents.detail.retry')}
          </Button>
        ) : null}
      </div>
      <FormError error={action.failure} />

      {run.status === 'failed' ? (
        <p role="alert" className="rounded-2xl border border-destructive/40 bg-card p-4 text-sm shadow-card">
          {t('agents.detail.error', { code: run.error_code ?? 'unknown' })}{' '}
          {run.error_code && (LLM_ERRORS as readonly string[]).includes(run.error_code)
            ? t(`agents.detail.errors.${run.error_code}` as AgtKey)
            : (run.error_message ?? '')}
        </p>
      ) : null}

      {run.result ? <RunResultView result={run.result} /> : null}

      <section className="space-y-3" aria-label={t('agents.detail.proposals')}>
        <h2 className="text-lg font-semibold">{t('agents.detail.proposals')}</h2>
        {run.proposals.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('agents.detail.noProposals')}</p>
        ) : (
          <ul className="space-y-3">
            {run.proposals.map((p) => (
              <ProposalCard
                key={p.id}
                proposal={p}
                org={org}
                runCompleted={run.status === 'completed'}
                onDecide={decide}
              />
            ))}
          </ul>
        )}
      </section>

      <LlmCallsList calls={run.llm_calls ?? []} />

      <section className="space-y-2" aria-label={t('agents.detail.toolCalls')}>
        <h2 className="text-lg font-semibold">{t('agents.detail.toolCalls')}</h2>
        <ul className="space-y-1 text-sm">
          {run.tool_calls.map((c) => (
            <li key={`${c.attempt}-${c.seq}`}>
              {t('agents.detail.toolOutcome', { tool: c.tool_key, outcome: c.outcome })}
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}

/** One run: status, the agent's evidence and limits, its proposals (with the decisions this person may make) and what it read. */
export function AgentRunPage() {
  const { t } = useAgt()
  useDocumentTitle('agents.nav.run')
  const { runId = '' } = useParams()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const resource = useResource((signal) => agentsApi.run(org, runId, signal), [org, runId], !!org && !!runId)
  return (
    <section className="space-y-5">
      <PageHeader
        title={t('agents.detail.title')}
        description={t('agents.common.noRecommendationsNote')}
        actions={
          <Link className="text-sm underline underline-offset-4" to={paths.agents}>
            {t('agents.detail.back')}
          </Link>
        }
      />
      <DataBoundary
        resource={resource}
        isEmpty={() => false}
        emptyTitle={t('agents.detail.loadFailed')}
        loadFailed={t('agents.detail.loadFailed')}
      >
        {(run) => <Run run={run} org={org} reload={resource.reload} />}
      </DataBoundary>
    </section>
  )
}
