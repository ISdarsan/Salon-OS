import { Bot, Eye, ShieldCheck, Workflow } from 'lucide-react'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { casesApi } from '@/services/demoService'
import type { CaseChild, CaseDetail, CaseOversight } from '@/types/demo'
import { CaseStateBadge } from './ScenarioCasesPage'

const humanize = (key: string) => key.replace(/[._]/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
const show = (value: unknown): string =>
  value === null || value === undefined ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)

interface ReasonItem {
  ref?: string
  kind?: string
  priority?: string
  note?: string
  uncertainty?: string
  confidence?: number
  draft?: string | null
  source?: string
}

/** What the model added to one agent's part of the case. Facts came from code; this is ranking, wording and drafts. */
function Reasoning({ child }: { child: CaseChild }) {
  const { t } = useTranslation()
  const r = child.case_reasoning as { summary?: string; items?: ReasonItem[]; draft_status?: string | null } | null
  if (!r) return null
  return (
    <div className="mt-2 space-y-2 rounded-xl bg-muted/40 p-3 text-sm">
      <p className="font-medium">{t('demo.case.reasoning')}</p>
      <p className="text-xs text-muted-foreground">{t('demo.case.reasoningHelp')}</p>
      {r.summary ? <p>{r.summary}</p> : null}
      <ul className="space-y-1">
        {(r.items ?? []).map((item, i) => (
          <li key={`${item.ref ?? i}`} className="rounded-md border bg-background p-2">
            <span className="flex flex-wrap items-center gap-2">
              <Badge variant="outline">{item.priority ?? 'normal'}</Badge>
              <Badge variant="secondary">{item.source === 'model' ? 'model' : 'code'}</Badge>
              <span>{item.note}</span>
            </span>
            {item.uncertainty ? <span className="block text-xs text-muted-foreground">{item.uncertainty}</span> : null}
            {item.draft ? (
              <span className="mt-1 block rounded bg-muted p-2 italic">
                {item.draft}
                {r.draft_status ? (
                  <span className="block text-xs not-italic text-muted-foreground">{r.draft_status}</span>
                ) : null}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  )
}

function Progress({ detail }: { detail: CaseDetail }) {
  const { t } = useTranslation()
  return (
    <section className="space-y-3" aria-labelledby="progress-heading">
      <h2 id="progress-heading" className="text-base font-semibold">
        {t('demo.case.progress')}
      </h2>
      {detail.steps.map((step) => (
        <div key={step.position} className="space-y-2 rounded-2xl border bg-card p-4 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-medium">{humanize(step.agent_key)}</p>
            <Badge variant={step.status === 'completed' ? 'default' : 'outline'}>{step.status}</Badge>
          </div>
          <p className="text-sm text-muted-foreground">{step.reason}</p>
          {step.error_code ? (
            <p role="alert" className="text-sm">
              {t('demo.case.error')}: {step.error_code}
            </p>
          ) : null}
          {step.children.length > 0 ? (
            <div className="space-y-2">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                {t('demo.case.children')}
              </p>
              <ul className="space-y-2">
                {step.children.map((c) => (
                  <li key={c.run_id} className="rounded-xl border p-3 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">{humanize(c.agent_key)}</span>
                      <Badge variant={c.status === 'completed' ? 'default' : 'outline'}>{c.status}</Badge>
                    </div>
                    {c.error_code ? <p className="text-xs">{c.error_code}</p> : null}
                    <Reasoning child={c} />
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ))}
    </section>
  )
}

function FlowStrip({ detail }: { detail: CaseDetail }) {
  const agentDone = detail.steps.some((step) => step.status === 'completed')
  const hasProposal = detail.proposals.length > 0
  const approved = detail.proposals.some((proposal) => proposal.status === 'approved')
  const steps = [
    { icon: Eye, label: 'Event', detail: 'Code detected', active: true },
    { icon: Workflow, label: 'Orchestrator', detail: detail.oversight ? 'Trace recorded' : 'Waiting', active: !!detail.oversight },
    { icon: Bot, label: 'Actual agents', detail: agentDone ? 'Steps completed' : detail.status, active: agentDone },
    { icon: Eye, label: 'Finding', detail: `${Object.keys(detail.findings).length} facts`, active: Object.keys(detail.findings).length > 0 },
    { icon: ShieldCheck, label: 'Approval', detail: approved ? 'Approved' : hasProposal ? 'Pending' : 'Not proposed', active: hasProposal },
  ]
  return (
    <section className="overflow-hidden rounded-3xl border bg-card p-4 shadow-card md:p-5" aria-label="Agent workflow">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        {steps.map((step, index) => (
          <div key={step.label} className="relative">
            {index < steps.length - 1 ? (
              <div aria-hidden="true" className="absolute top-5 left-[calc(50%+24px)] hidden h-px w-[calc(100%-48px)] bg-border lg:block" />
            ) : null}
            <div className="reveal relative z-10 flex min-h-24 flex-col items-center justify-center rounded-2xl border bg-background px-3 text-center" style={{ ['--i' as string]: index }}>
              <span className={step.active ? 'grid size-10 place-items-center rounded-full bg-[var(--copper)]/12 text-[var(--copper)]' : 'grid size-10 place-items-center rounded-full bg-muted text-muted-foreground'}>
                <step.icon className="size-5" aria-hidden="true" />
              </span>
              <p className="mt-2 text-xs font-semibold">{step.label}</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">{step.detail}</p>
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

function Oversight({ oversight }: { oversight: CaseOversight | null }) {
  const { t } = useTranslation()
  return (
    <section className="space-y-3 rounded-2xl border bg-card p-4 shadow-card" aria-labelledby="oversight-heading">
      <h2 id="oversight-heading" className="text-base font-semibold">
        {t('demo.case.oversight')}
      </h2>
      {oversight === null ? (
        <p className="text-sm text-muted-foreground">{t('demo.case.noTrace')}</p>
      ) : (
        <div className="space-y-4 text-sm">
          <div>
            <p className="font-medium">{t('demo.case.routing')}</p>
            <p className="text-xs text-muted-foreground">{t('demo.case.routingHelp')}</p>
            <ul className="mt-1 list-disc pl-5">
              {oversight.routing.map((r) => (
                <li key={r.agent}>
                  <span className="font-medium">{humanize(r.agent)}</span> — {r.why}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <p className="font-medium">{t('demo.case.conflicts')}</p>
            {oversight.conflicts.length === 0 ? (
              <p className="text-muted-foreground">{t('demo.case.noConflicts')}</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {oversight.conflicts.map((c) => (
                  <li key={c.kind} className="rounded-md border p-2">
                    {c.description}
                    <span className="block text-xs text-muted-foreground">
                      {c.agents.map(humanize).join(' · ')} — {c.evidence.join('; ')}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <p className="font-medium">{t('demo.case.escalations')}</p>
            {oversight.escalations.length === 0 ? (
              <p className="text-muted-foreground">{t('demo.case.noEscalations')}</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {oversight.escalations.map((e) => (
                  <li key={e.code} className="rounded-md border p-2">
                    <Badge variant="outline">{t('demo.case.escalateTo', { who: e.to })}</Badge> {e.detail}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <p className="font-medium">{t('demo.case.trace')}</p>
            {oversight.trace.length === 0 ? (
              <p className="text-muted-foreground">{t('demo.case.noTrace')}</p>
            ) : (
              <ol className="mt-1 space-y-1">
                {oversight.trace.map((e) => (
                  <li key={e.n} className="flex gap-2 rounded-md bg-muted/40 p-2">
                    <span className="w-6 text-right text-muted-foreground">{e.n}</span>
                    <span>
                      <span className="font-medium">{humanize(e.actor)}</span> · {humanize(e.event)}
                      <span className="block text-xs text-muted-foreground">{e.detail}</span>
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      )}
    </section>
  )
}

/** One case: the code's findings, a Start button, live agent progress, the Orchestrator's trace and the proposals. */
export function ScenarioCasePage() {
  const { t } = useTranslation()
  useDocumentTitle('demo.nav.cases')
  const { caseId = '' } = useParams()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const detail = useResource((signal) => casesApi.get(org, caseId, signal), [org, caseId], !!org)
  const start = useAction()
  const status = detail.data?.status
  const reload = detail.reload
  // while the worker runs the agents, the page keeps itself current
  useEffect(() => {
    if (status !== 'running') return
    const timer = window.setInterval(reload, 3000)
    return () => window.clearInterval(timer)
  }, [status, reload])
  return (
    <section className="space-y-5">
      <PageHeader title={detail.data?.title ?? t('demo.cases.title')} description={t('demo.cases.description')} />
      <Link className="text-sm underline underline-offset-4" to="/cases">
        {t('demo.common.back')}
      </Link>
      <DataBoundary
        resource={detail}
        isEmpty={() => false}
        emptyTitle={t('demo.cases.empty')}
        loadFailed={t('demo.common.loadFailed')}
      >
        {(c) => (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center gap-3">
              <CaseStateBadge status={c.status} />
              {c.status === 'open' && permissions.canAnywhere(Perm.AGENT_RUN) ? (
                <Button
                  disabled={start.busy}
                  onClick={() => void start.run(() => casesApi.start(org, c.id)).then((ok) => ok && reload())}
                >
                  {start.busy ? t('demo.case.starting') : t('demo.case.start')}
                </Button>
              ) : null}
              {start.done ? <span role="status">{t('demo.case.started')}</span> : null}
            </div>
            <FormError error={start.failure} />
            <FlowStrip detail={c} />
            <section
              className="relative overflow-hidden rounded-3xl border bg-card p-5 shadow-card"
              aria-labelledby="findings-heading"
            >
              <div aria-hidden="true" className="absolute top-0 right-0 h-28 w-28 rounded-bl-full bg-[var(--copper)]/6" />
              <div className="relative">
                <p className="text-xs font-medium tracking-[0.14em] text-[var(--copper)] uppercase">Deterministic facts</p>
                <h2 id="findings-heading" className="mt-1 text-xl font-semibold">
                  {t('demo.case.findings')}
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">{t('demo.case.findingsHelp')}</p>
              </div>
              <dl className="relative mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {Object.entries(c.findings)
                  .filter(([, v]) => typeof v !== 'object' || v === null)
                  .map(([k, v]) => (
                    <div key={k} className="rounded-xl border bg-background px-3 py-2.5">
                      <dt className="text-xs text-muted-foreground">{humanize(k)}</dt>
                      <dd className="mt-0.5 font-semibold tabular-nums">{show(v)}</dd>
                    </div>
                  ))}
              </dl>
            </section>
            {c.status !== 'open' ? <Progress detail={c} /> : null}
            <Oversight oversight={c.oversight} />
            <section className="space-y-2" aria-labelledby="case-proposals-heading">
              <h2 id="case-proposals-heading" className="text-base font-semibold">
                {t('demo.case.proposals')}
              </h2>
              {c.proposals.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('demo.case.noProposals')}</p>
              ) : (
                <ul className="space-y-2">
                  {c.proposals.map((p) => (
                    <li
                      key={p.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 text-sm"
                    >
                      <span>
                        {p.summary}
                        <span className="block text-xs text-muted-foreground">
                          {humanize(p.action_key)} · {humanize(p.agent_key)}
                        </span>
                      </span>
                      <Badge variant={p.status === 'approved' ? 'default' : 'outline'}>{p.status}</Badge>
                    </li>
                  ))}
                </ul>
              )}
              <Link className="text-sm underline underline-offset-4" to="/agents/proposals">
                {t('demo.case.goApprovals')}
              </Link>
            </section>
          </div>
        )}
      </DataBoundary>
    </section>
  )
}
