import { ListChecks } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { ProposalCard } from '@/components/agents/parts'
import { ProposalExecutor } from '@/components/agents/ProposalExecutor'
import { useAgt } from '@/components/agents/useAgt'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { agentsApi } from '@/services/agentsService'
import type { Proposal } from '@/types/agents'
import { runPath } from './AgentsPage'

/** Pending proposals from agents. A decision is recorded only; nothing is executed. The server re-checks every decision. */
export function AgentProposalsPage() {
  const { t } = useAgt()
  useDocumentTitle('agents.nav.proposals')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const [status, setStatus] = useState<'pending' | 'approved'>('pending')
  const resource = useResource(
    (signal) =>
      agentsApi.proposals(org, selectedBranchId ? { branchId: selectedBranchId, status } : { status }, signal),
    [org, selectedBranchId, status],
    !!org,
  )
  const decide = async (proposal: Proposal, approve: boolean, note: string | null) => {
    await agentsApi.decide(org, proposal.id, approve, note)
    resource.reload()
  }
  return (
    <section className="space-y-5">
      <PageHeader title={t('agents.proposals.title')} description={t('agents.proposals.description')} />
      {resource.data ? (
        <div className="reveal relative overflow-hidden rounded-3xl border bg-card p-5 shadow-card">
          <div aria-hidden="true" className="absolute top-0 right-0 h-28 w-28 rounded-bl-full bg-[var(--copper)]/7" />
          <p className="text-xs font-medium tracking-[0.14em] text-[var(--copper)] uppercase">Human decisions</p>
          <div className="mt-2 flex flex-wrap items-end justify-between gap-3">
            <p className="hero-title text-3xl tabular-nums">{resource.data.total}</p>
            <p className="max-w-sm text-sm text-muted-foreground">
              {status === 'pending'
                ? 'These actions are proposals only. Nothing changes until approval and execution confirm.'
                : 'Reviewed proposals and their recorded decisions.'}
            </p>
          </div>
        </div>
      ) : null}
      <div className="max-w-xs">
        <SelectField
          label={t('agents.proposals.showing')}
          value={status}
          onChange={(e) => setStatus(e.target.value as 'pending' | 'approved')}
        >
          <option value="pending">{t('agents.proposals.filterPending')}</option>
          <option value="approved">{t('agents.proposals.filterApproved')}</option>
        </SelectField>
      </div>
      <DataBoundary
        resource={resource}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={ListChecks}
        emptyTitle={t('agents.proposals.empty')}
        loadFailed={t('agents.proposals.loadFailed')}
      >
        {(page) => (
          <ul className="space-y-3">
            {page.items.map((p) => (
              <ProposalCard
                key={p.id}
                proposal={p}
                org={org}
                onDecide={decide}
                footer={
                  <>
                    {p.status === 'approved' ? <ProposalExecutor proposal={p} org={org} /> : null}
                    <Link className="text-xs underline underline-offset-4" to={runPath(p.run_id)}>
                      {t('agents.proposals.viewRun')}
                    </Link>
                  </>
                }
              />
            ))}
          </ul>
        )}
      </DataBoundary>
    </section>
  )
}
