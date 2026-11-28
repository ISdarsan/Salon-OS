import { useState, type ReactNode } from 'react'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useSession } from '@/features/session/useSession'
import { Perm } from '@/lib/permissions'
import { cn } from '@/lib/utils'
import type { AgentResult, ItemAnalysis, LlmCall, Proposal, ReasoningMeta } from '@/types/agents'
import { useAgt, type AgtKey } from './useAgt'

/** Mirrors the server: the branch Manager may decide their own S2 and S3 proposals (audited, enforced by the database). */
export const SELF_DECIDABLE = new Set(['scheduling.reassign_booking', 'cx.complaint_followup'])

export const humanize = (key: string) => key.replace(/[._]/g, ' ').replace(/^\w/, (c) => c.toUpperCase())

type Row = Record<string, unknown>
const rows = (value: unknown): Row[] => (Array.isArray(value) ? (value as Row[]) : [])
const text = (value: unknown): string => (value === null || value === undefined ? '' : String(value))
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : [])

const STATUS_VARIANT: Record<string, 'default' | 'secondary' | 'outline'> = {
  completed: 'default',
  approved: 'default',
  ok: 'default',
  complete: 'default',
  running: 'secondary',
  pending: 'secondary',
  partial: 'outline',
  failed: 'outline',
  rejected: 'outline',
  cancelled: 'secondary',
  no_data: 'outline',
}

/** A translated status chip for runs, proposals and results. The label is the status itself, never colour alone. */
export function StatusChip({ status }: { status: string }) {
  const { t } = useAgt()
  const known = status in STATUS_VARIANT
  return (
    <Badge variant={STATUS_VARIANT[status] ?? 'outline'}>
      {known ? t(`agents.status.${status}` as AgtKey) : status}
    </Badge>
  )
}

export function RiskChip({ risk }: { risk: string }) {
  const { t } = useAgt()
  const consequential = risk !== 'advisory' // unknown tiers are treated as consequential, like the server
  return (
    <Badge
      variant={consequential ? 'outline' : 'secondary'}
      title={t(consequential ? 'agents.common.consequentialHint' : 'agents.common.advisoryHint')}
    >
      {t(consequential ? 'agents.common.consequential' : 'agents.common.advisory')}
    </Badge>
  )
}

function Card({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <li className={cn('reveal lift space-y-2 rounded-2xl border bg-card p-4 shadow-card', className)}>{children}</li>
  )
}

function Bullets({ label, items }: { label: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <div>
      <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</div>
      <ul className="list-disc space-y-0.5 pl-5 text-sm">
        {items.map((e) => (
          <li key={e}>{e}</li>
        ))}
      </ul>
    </div>
  )
}

function Facts({ data }: { data: Row }) {
  const entries = Object.entries(data).filter(([, v]) => v !== null && v !== undefined && typeof v !== 'object')
  if (entries.length === 0) return null
  return (
    <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-2">
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt className="inline font-medium">{humanize(k)}: </dt>
          <dd className="inline tabular-nums">{text(v)}</dd>
        </div>
      ))}
    </dl>
  )
}

/** One analysis item (an inventory line, a finding, a pattern...): evidence first, then the suggestion and the doubt. */
function Finding({ item, title }: { item: Row; title: string }) {
  const { t } = useAgt()
  const sample = item.sample_size
  const analysis = (item.analysis ?? null) as ItemAnalysis | null
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-semibold">{title}</h4>
        {text(item.confidence) ? (
          <Badge variant="outline">
            {t('agents.detail.confidence')}: {humanize(text(item.confidence))}
          </Badge>
        ) : null}
      </div>
      {analysis ? (
        <div className="space-y-1 rounded-xl bg-muted/50 p-3 text-sm" data-testid="analysis">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={analysis.priority === 'high' ? 'default' : 'secondary'}>
              {t('agents.detail.priority', { level: humanize(analysis.priority).toLowerCase() })}
            </Badge>
            {analysis.source === 'code' ? (
              <span className="text-xs text-muted-foreground">{t('agents.detail.fromCode')}</span>
            ) : null}
          </div>
          {analysis.note ? <p>{analysis.note}</p> : null}
        </div>
      ) : null}
      {text(item.recommendation) ? (
        <p className="text-sm">
          {t('agents.detail.recommendation')}: {humanize(text(item.recommendation))}
        </p>
      ) : null}
      <Bullets
        label={t('agents.detail.evidence')}
        items={Array.isArray(item.evidence) ? strings(item.evidence) : text(item.evidence) ? [text(item.evidence)] : []}
      />
      {typeof sample === 'number' ? (
        <p className="text-xs text-muted-foreground">{t('agents.detail.sample', { n: sample })}</p>
      ) : null}
      {text(item.uncertainty) || analysis?.uncertainty ? (
        <p className="text-sm text-muted-foreground">
          {t('agents.detail.uncertainty')}: {text(item.uncertainty) || analysis?.uncertainty}
        </p>
      ) : null}
      {text(item.caveat) ? <p className="text-sm text-muted-foreground">{text(item.caveat)}</p> : null}
      {text(item.proposed_next_action) ||
      text(item.suggestion) ||
      text(item.follow_up) ||
      text(item.suggested_approach) ? (
        <p className="text-sm">
          {t('agents.detail.nextAction')}:{' '}
          {text(item.proposed_next_action) ||
            text(item.suggestion) ||
            text(item.follow_up) ||
            text(item.suggested_approach)}
        </p>
      ) : null}
      {item.supporting_data && typeof item.supporting_data === 'object' ? (
        <details className="text-sm">
          <summary className="cursor-pointer">{t('agents.detail.supporting')}</summary>
          <Facts data={item.supporting_data as Row} />
        </details>
      ) : null}
    </Card>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <h3 className="text-lg font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function List({
  title,
  items,
  render,
}: {
  title: string
  items: Row[]
  render: (item: Row, index: number) => ReactNode
}) {
  if (items.length === 0) return null
  return (
    <Section title={title}>
      <ul className="space-y-3">{items.map((item, i) => render(item, i))}</ul>
    </Section>
  )
}

const ms = (n: number | null | undefined) => (n === null || n === undefined ? '—' : `${n} ms`)

/** Proof of how a result was produced: which model, how long, and everything the code refused to accept. */
export function ReasoningPanel({ reasoning }: { reasoning: ReasoningMeta }) {
  const { t } = useAgt()
  const used = reasoning.mode === 'llm'
  return (
    <details className="rounded-2xl border bg-card p-4 text-sm shadow-card" data-testid="reasoning">
      <summary className="cursor-pointer font-medium">{t('agents.reasoning.title')}</summary>
      <div className="mt-3 space-y-2">
        <p>{t(used ? 'agents.reasoning.used' : 'agents.reasoning.skipped')}</p>
        {used ? (
          <>
            <Facts
              data={{
                [t('agents.reasoning.model')]: reasoning.model,
                [t('agents.reasoning.provider')]: [reasoning.provider, reasoning.tier].filter(Boolean).join(' · '),
                [t('agents.reasoning.calls')]: reasoning.calls,
                [t('agents.reasoning.time')]: ms(reasoning.total_ms),
                [t('agents.reasoning.firstToken')]: ms(reasoning.ttft_ms),
                [t('agents.reasoning.load')]: ms(reasoning.load_ms),
                [t('agents.reasoning.tokens')]: `${reasoning.prompt_tokens} / ${reasoning.completion_tokens}`,
              }}
            />
            <p className="text-xs text-muted-foreground">
              {t(
                reasoning.summary_source === 'model' ? 'agents.reasoning.summaryModel' : 'agents.reasoning.summaryCode',
              )}
              {reasoning.candidates_total > 0
                ? ` · ${t('agents.reasoning.reviewed', { done: reasoning.candidates_reasoned, total: reasoning.candidates_total })}`
                : ''}
              {reasoning.fallback_used ? ` · ${t('agents.reasoning.fallback')}` : ''}
            </p>
            {reasoning.tool_plan ? (
              <Bullets label={t('agents.reasoning.toolPlan')} items={reasoning.tool_plan} />
            ) : null}
          </>
        ) : null}
        {reasoning.issues.length > 0 ? (
          <Bullets
            label={t('agents.reasoning.issues')}
            items={reasoning.issues.map((i) => {
              const key = `agents.reasoning.issue.${i.code}` as AgtKey
              const label = t(key)
              return `${label === key ? humanize(i.code) : label}${i.detail ? ` (${i.detail})` : ''}`
            })}
          />
        ) : used ? (
          <p className="text-xs text-muted-foreground">{t('agents.reasoning.noIssues')}</p>
        ) : null}
      </div>
    </details>
  )
}

/** The model calls a run made (counts and timings only): shown on the run page so the speed is never hidden. */
export function LlmCallsList({ calls }: { calls: LlmCall[] }) {
  const { t } = useAgt()
  if (calls.length === 0) return null
  return (
    <section className="space-y-2" aria-label={t('agents.reasoning.calls_title')}>
      <h2 className="text-lg font-semibold">{t('agents.reasoning.calls_title')}</h2>
      <ul className="space-y-1 text-sm">
        {calls.map((c) => (
          <li key={`${c.attempt}-${c.seq}`}>
            {humanize(c.purpose)} — {c.provider} {c.model} — {humanize(c.outcome)} —{' '}
            {t('agents.reasoning.ms', { ms: c.total_ms })}
            {c.error_code ? ` (${c.error_code})` : ''}
          </li>
        ))}
      </ul>
    </section>
  )
}

/** The structured result of any agent: summary, freshness, limitations, then the agent's own evidence lists. */
export function RunResultView({ result, nested = false }: { result: AgentResult; nested?: boolean }) {
  const { t } = useAgt()
  const fresh = result.freshness
  const status = result.outcome ?? result.status
  const limits = rows(result.limitations)
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          {nested ? (
            <h3 className="text-lg font-semibold">{humanize(text(result.agent))}</h3>
          ) : (
            <h2 className="text-lg font-semibold">{t('agents.detail.summary')}</h2>
          )}
          {status ? <StatusChip status={status} /> : null}
        </div>
        {result.outcome === 'unsupported' ? (
          <p role="status" className="text-sm">
            {t('agents.detail.unsupported')}
          </p>
        ) : null}
        {result.summary ? <p className="text-sm">{result.summary}</p> : null}
        {strings(result.next_steps).length > 0 ? (
          <Bullets label={t('agents.detail.nextSteps')} items={strings(result.next_steps)} />
        ) : null}
        {fresh?.data_read_at ? (
          <p className="text-xs text-muted-foreground">
            {t('agents.detail.freshness', { at: new Date(fresh.data_read_at).toLocaleString() })}
            {fresh.window_start && fresh.window_end
              ? ` · ${t('agents.detail.window', { from: new Date(fresh.window_start).toLocaleDateString(), to: new Date(fresh.window_end).toLocaleDateString() })}`
              : ''}
          </p>
        ) : null}
      </div>
      {limits.length > 0 ? (
        <Section title={t('agents.detail.limitations')}>
          <ul className="space-y-1 rounded-2xl border bg-card p-4 text-sm shadow-card">
            {limits.map((l) => (
              <li key={text(l.code)}>{text(l.message)}</li>
            ))}
          </ul>
        </Section>
      ) : null}

      {result.agent === 'inventory' ? (
        <>
          <List
            title={t('agents.detail.lowStock')}
            items={rows(result.low_stock)}
            render={(i) => (
              <Finding
                key={text(i.product_id)}
                item={i}
                title={`${text(i.product_name)} — ${text(i.current_stock)} ${text(i.unit)}`}
              />
            )}
          />
          <List
            title={t('agents.detail.unusual')}
            items={rows(result.unusual_stock)}
            render={(i) => <Finding key={text(i.product_id)} item={i} title={text(i.product_name)} />}
          />
        </>
      ) : null}

      {result.agent === 'scheduling' ? (
        <>
          <List
            title={t('agents.detail.days')}
            items={rows(result.days)}
            render={(d) => (
              <Card key={text(d.day)}>
                <h4 className="font-semibold">{text(d.day)}</h4>
                <Facts data={{ appointments: d.appointments, unassigned: d.unassigned }} />
                <ul className="space-y-0.5 text-sm" aria-label={t('agents.detail.staff')}>
                  {rows(d.staff).map((s) => (
                    <li key={text(s.staff_id)}>
                      {text(s.name)} — {humanize(text(s.status))}
                      {strings(s.reasons).length ? ` (${strings(s.reasons).map(humanize).join(', ')})` : ''}
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          />
          <List
            title={t('agents.detail.findings')}
            items={rows(result.findings)}
            render={(f, i) => (
              <Finding
                key={i}
                item={f}
                title={`${humanize(text(f.kind))} — ${text(f.day)}${text(f.staff_name) ? ` — ${text(f.staff_name)}` : ''}`}
              />
            )}
          />
        </>
      ) : null}

      {result.agent === 'quality' ? (
        <>
          {result.observed && typeof result.observed === 'object' ? (
            <Section title={t('agents.detail.observed')}>
              <div className="rounded-2xl border bg-card p-4 shadow-card">
                <Facts data={result.observed as Row} />
              </div>
            </Section>
          ) : null}
          <List
            title={t('agents.detail.inferred')}
            items={rows(result.inferred_patterns)}
            render={(p, i) => <Finding key={i} item={p} title={`${humanize(text(p.kind))}: ${text(p.subject)}`} />}
          />
        </>
      ) : null}

      {result.agent === 'customer_experience' ? (
        <>
          <List
            title={t('agents.detail.issues')}
            items={rows(result.unresolved_issues)}
            render={(i) => (
              <Finding
                key={text(i.complaint_id)}
                item={i}
                title={`${text(i.category)} — ${text(i.priority)}${i.overdue ? ' — overdue' : ''}`}
              />
            )}
          />
          <List
            title={t('agents.detail.opportunities')}
            items={rows(result.service_recovery_opportunities)}
            render={(o, i) => <Finding key={i} item={o} title={humanize(text(o.kind))} />}
          />
          {rows(result.drafts).length ? (
            <Section title={t('agents.detail.drafts')}>
              <p className="text-sm text-muted-foreground">{t('agents.detail.draftNote')}</p>
              <ul className="space-y-3">
                {rows(result.drafts).map((d, i) => (
                  <Card key={i}>
                    <pre className="whitespace-pre-wrap font-sans text-sm">{text(d.text)}</pre>
                    <p className="text-xs text-muted-foreground">{text(d.notes)}</p>
                  </Card>
                ))}
              </ul>
            </Section>
          ) : null}
        </>
      ) : null}

      {result.agent === 'orchestrator' ? (
        <>
          <List
            title={t('agents.detail.invoked')}
            items={rows(result.invoked)}
            render={(i) => (
              <Card key={text(i.agent)}>
                <div className="flex flex-wrap items-center gap-2">
                  <h4 className="font-semibold">{humanize(text(i.agent))}</h4>
                  <StatusChip status={text(i.status)} />
                </div>
                <p className="text-sm text-muted-foreground">
                  {t('agents.detail.why')}: {text(i.why)}
                  {text(i.reason) ? ` (${text(i.reason)})` : ''}
                </p>
              </Card>
            )}
          />
          <List
            title={t('agents.detail.conflicts')}
            items={rows(result.conflicts)}
            render={(c, i) => <Finding key={i} item={{ ...c, evidence: c.evidence }} title={text(c.description)} />}
          />
          {Object.entries((result.results ?? {}) as Record<string, AgentResult>).map(([key, child]) => (
            <details key={key} className="rounded-2xl border bg-card p-4 shadow-card">
              <summary className="cursor-pointer font-medium">{humanize(key)}</summary>
              <div className="mt-4">
                <RunResultView result={child} nested />
              </div>
            </details>
          ))}
        </>
      ) : null}
      {result.reasoning ? <ReasoningPanel reasoning={result.reasoning} /> : null}
      {typeof result.note === 'string' ? <p className="text-xs text-muted-foreground">{result.note}</p> : null}
    </div>
  )
}

/** A pending (or decided) proposal with the approve / reject controls this person is allowed to use (the server decides). */
function ProposalEvidence({ proposal }: { proposal: Proposal }) {
  const payload = proposal.payload
  const entries: { label: string; value: string }[] = []
  if (proposal.action_key === 'inventory.shelf_recount') {
    if (payload.counted_units !== undefined) entries.push({ label: 'Detected count', value: String(payload.counted_units) })
    if (payload.ledger_quantity !== undefined) entries.push({ label: 'Ledger quantity', value: String(payload.ledger_quantity) })
  } else if (proposal.action_key === 'scheduling.reassign_booking') {
    if (Array.isArray(payload.candidate_staff_ids)) entries.push({ label: 'Candidate stylists', value: String(payload.candidate_staff_ids.length) })
  } else if (proposal.action_key === 'inventory.reorder_review') {
    if (payload.shortfall !== undefined) entries.push({ label: 'Shortfall', value: String(payload.shortfall) })
  } else if (proposal.action_key === 'cx.winback_offer') {
    if (Array.isArray(payload.customer_ids)) entries.push({ label: 'Consented customers', value: String(payload.customer_ids.length) })
  }
  if (entries.length === 0) return null
  return (
    <dl className="grid gap-2 rounded-xl border bg-background p-3 text-sm sm:grid-cols-3">
      {entries.map((entry) => (
        <div key={entry.label}>
          <dt className="text-xs text-muted-foreground">{entry.label}</dt>
          <dd className="mt-0.5 font-semibold tabular-nums">{entry.value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function ProposalCard({
  proposal,
  org,
  runCompleted = true,
  onDecide,
  footer,
}: {
  proposal: Proposal
  org: string
  runCompleted?: boolean
  onDecide: (proposal: Proposal, approve: boolean, note: string | null) => Promise<unknown>
  footer?: ReactNode
}) {
  const { t } = useAgt()
  const { state } = useSession()
  const { can } = usePermissions()
  const [dialog, setDialog] = useState<'approve' | 'reject' | null>(null)
  const me = state.status === 'ready' ? state.me.profile.id : null
  const advisory = proposal.risk === 'advisory'
  const own = me !== null && me === proposal.requested_by
  const holdsRights =
    can(Perm.AGENT_APPROVE, proposal.branch_id) &&
    (!proposal.required_permission || can(proposal.required_permission, proposal.branch_id))
  let blocked: AgtKey | null = null
  if (!runCompleted) blocked = 'agents.detail.notDecidable'
  else if (!holdsRights) blocked = 'agents.proposals.lacksRight'
  else if (own && !advisory && !SELF_DECIDABLE.has(proposal.action_key)) blocked = 'agents.proposals.needsAnother'
  const pending = proposal.status === 'pending'
  return (
    <li className="reveal lift space-y-2 rounded-2xl border bg-card p-4 shadow-card" data-org={org}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-semibold">{proposal.summary}</h4>
        <div className="flex gap-2">
          <RiskChip risk={proposal.risk} />
          <StatusChip status={proposal.status} />
        </div>
      </div>
      <ProposalEvidence proposal={proposal} />
      <p className="text-xs text-muted-foreground">
        {t('agents.proposals.forAction')}: {humanize(proposal.action_key)} · {humanize(proposal.agent_key)}
      </p>
      {pending && own && advisory && !blocked ? (
        <p className="text-xs text-muted-foreground">{t('agents.proposals.ownAdvisory')}</p>
      ) : null}
      {pending && own && !advisory && !blocked ? (
        <p className="text-xs text-muted-foreground">{t('agents.proposals.ownSelfDecidable')}</p>
      ) : null}
      {pending && blocked ? (
        <p role="status" className="text-sm text-muted-foreground">
          {t(blocked)}
        </p>
      ) : null}
      {pending ? (
        <div className="flex gap-2">
          <Button size="sm" disabled={blocked !== null} onClick={() => setDialog('approve')}>
            {t('agents.proposals.approve')}
          </Button>
          <Button size="sm" variant="outline" disabled={blocked !== null} onClick={() => setDialog('reject')}>
            {t('agents.proposals.reject')}
          </Button>
        </div>
      ) : proposal.decided_at ? (
        <p className="text-xs text-muted-foreground">
          {t('agents.proposals.decided')}: {new Date(proposal.decided_at).toLocaleString()}
          {proposal.decision_note ? ` — ${proposal.decision_note}` : ''}
        </p>
      ) : null}
      {footer}
      {dialog ? (
        <ConfirmDialog
          title={t(dialog === 'approve' ? 'agents.proposals.approveTitle' : 'agents.proposals.rejectTitle')}
          description={t(dialog === 'approve' ? 'agents.proposals.approveBody' : 'agents.proposals.rejectBody')}
          confirmLabel={t(dialog === 'approve' ? 'agents.proposals.approve' : 'agents.proposals.reject')}
          askReason
          reasonLabel={t('agents.proposals.note')}
          destructive={dialog === 'reject'}
          onConfirm={(note) => onDecide(proposal, dialog === 'approve', note || null)}
          onClose={() => setDialog(null)}
        />
      ) : null}
    </li>
  )
}
