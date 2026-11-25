import { ListChecks } from 'lucide-react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { ProposalCard } from '@/components/agents/parts'
import { useAgt } from '@/components/agents/useAgt'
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
  const resource = useResource(
    (signal) =>
      agentsApi.proposals(
        org,
        selectedBranchId ? { branchId: selectedBranchId, status: 'pending' } : { status: 'pending' },
        signal,
      ),
    [org, selectedBranchId],
    !!org,
  )
  const decide = async (proposal: Proposal, approve: boolean, note: string | null) => {
    await agentsApi.decide(org, proposal.id, approve, note)
    resource.reload()
  }
  return (
    <section className="space-y-5">
      <PageHeader title={t('agents.proposals.title')} description={t('agents.proposals.description')} />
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
                  <Link className="text-xs underline underline-offset-4" to={runPath(p.run_id)}>
                    {t('agents.proposals.viewRun')}
                  </Link>
                }
              />
            ))}
          </ul>
        )}
      </DataBoundary>
    </section>
  )
}
