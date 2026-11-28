import { cleanup, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { buildInput, initialValues } from '@/components/agents/InputForm'
import {
  BRANCH_1,
  ORG_ID,
  OWNER_PERMISSIONS,
  SESSION,
  branchPage,
  errorResponse,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'
import type { AgentInfo, Proposal, RunDetail } from '@/types/agents'

// STUBBED API: these tests prove the screens (what is shown, what is asked of the server); the backend tests prove the rules.
const BASE = `/api/v1/organizations/${ORG_ID}`
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const BASIC = ['organization.read', 'branch.read']
const AGENT_RUN = ['agent.read', 'agent.run']
const manager = membership('branch_manager', BRANCH_1, [
  ...BASIC,
  ...AGENT_RUN,
  'agent.approve',
  'inventory.purchase.create',
])
const owner = membership('owner', null, [
  ...OWNER_PERMISSIONS,
  ...BASIC,
  ...AGENT_RUN,
  'agent.approve',
  'agent.configure',
  'inventory.purchase.create',
])
const staff = membership('staff', BRANCH_1, [...BASIC])
const signedIn = () => makeAuthClient(SESSION)

const INVENTORY_SCHEMA = {
  properties: {
    window_days: { type: 'integer', title: 'Window Days', default: 30, minimum: 7, maximum: 90 },
    include_unusual_stock: { type: 'boolean', title: 'Include Unusual Stock', default: true },
  },
}

const REASONING = {
  mode: 'llm' as const,
  provider: 'ollama',
  model: 'gemma3:4b',
  tier: 'default',
  prompt_tokens: 410,
  completion_tokens: 120,
  ttft_ms: 640,
  total_ms: 7300,
  load_ms: 12,
  calls: 1,
  fallback_used: false,
  tool_plan: null,
  summary_source: 'model' as const,
  candidates_reasoned: 1,
  candidates_total: 1,
  issues: [{ code: 'unsupported_number', ref: 'c1', detail: '73' }],
}

function agent(over: Partial<AgentInfo> = {}): AgentInfo {
  return {
    key: 'inventory',
    name: 'Inventory Agent',
    description: 'Reads this branch stock and proposes a reorder review.',
    version: '1.0.0',
    enabled: true,
    enabled_for_organization: true,
    available: true,
    unavailable_reason: null,
    kill_switch_active: false,
    allowed_tools: ['inventory.stock_snapshot'],
    data_permissions: ['inventory.read'],
    proposable_actions: [
      { key: 'inventory.reorder_review', risk: 'consequential', required_permission: 'inventory.purchase.create' },
    ],
    orchestrates: [],
    input_schema: INVENTORY_SCHEMA,
    ...over,
  }
}

function run(over: Partial<RunDetail> = {}): RunDetail {
  return {
    id: 'run-1',
    organization_id: ORG_ID,
    branch_id: BRANCH_1,
    parent_run_id: null,
    agent_key: 'inventory',
    agent_version: '1.0.0',
    status: 'completed',
    requested_by: 'profile-1',
    attempt: 1,
    started_at: '2026-11-20T10:00:00Z',
    completed_at: '2026-11-20T10:00:01Z',
    duration_ms: 12,
    error_code: null,
    error_message: null,
    created_at: '2026-11-20T10:00:00Z',
    input: {},
    tool_calls: [
      {
        attempt: 1,
        seq: 1,
        tool_key: 'inventory.stock_snapshot',
        outcome: 'succeeded',
        arguments: {},
        result_summary: null,
        error_code: null,
        created_at: '2026-11-20T10:00:00Z',
      },
    ],
    proposals: [],
    result: {
      agent: 'inventory',
      status: 'partial',
      summary: '1 of 3 products are at or below their threshold.',
      freshness: {
        data_read_at: '2026-11-20T10:00:00Z',
        window_start: '2026-10-21T10:00:00Z',
        window_end: '2026-11-20T10:00:00Z',
      },
      limitations: [
        {
          code: 'no_supplier_lead_time',
          message: 'Supplier lead times are not recorded, so no reorder quantity is suggested.',
        },
      ],
      low_stock: [
        {
          product_id: 'p1',
          product_name: 'Test Shampoo',
          current_stock: '8.000',
          unit: 'piece',
          recommendation: 'review_reorder',
          confidence: 'medium',
          evidence: ['Current stock 8.000 piece is at or below the configured threshold 50.000.'],
          uncertainty: 'Too few movements to estimate a usage rate reliably.',
          proposed_next_action: 'A person with purchasing rights should decide whether and how much to order.',
          supporting_data: { usage_per_day: null, movements_in_window: 1 },
        },
      ],
      unusual_stock: [],
    },
    ...over,
  }
}

function proposal(over: Partial<Proposal> = {}): Proposal {
  return {
    id: 'prop-1',
    organization_id: ORG_ID,
    branch_id: BRANCH_1,
    run_id: 'run-1',
    agent_key: 'inventory',
    action_key: 'inventory.reorder_review',
    summary: 'Review reorder of Test Shampoo',
    payload: {},
    required_permission: 'inventory.purchase.create',
    risk: 'consequential',
    status: 'pending',
    requested_by: 'someone-else',
    decided_by: null,
    decided_at: null,
    decision_note: null,
    created_at: '2026-11-20T10:00:00Z',
    ...over,
  }
}

const backend = (memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) => ({
  '/api/v1/me': makeMe(memberships),
  [`${BASE}/branches`]: branchPage([B1]),
  [`${BASE}/agents`]: [
    agent(),
    agent({
      key: 'quality',
      name: 'Quality Agent',
      enabled_for_organization: false,
      available: false,
      unavailable_reason: 'not_enabled_for_organization',
      proposable_actions: [{ key: 'quality.pattern_review', risk: 'advisory', required_permission: null }],
    }),
  ],
  [`${BASE}/agent-runs`]: { items: [], total: 0, limit: 10, offset: 0 },
  ...extra,
})
const calls = (spy: ReturnType<typeof mockApi>, path: string, method: string) =>
  spy.mock.calls.filter(
    ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
  )

afterEach(() => vi.restoreAllMocks())

describe('agent navigation follows permissions', () => {
  it('shows agents to a manager and proposals to an approver, nothing to staff', async () => {
    mockApi(backend([manager]))
    const first = renderApp({ path: '/branch', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'AI agents' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Agent proposals' })).toBeInTheDocument()
    first.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend([staff]))
    renderApp({ path: '/staff', client: signedIn() })
    const staffNav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(staffNav).queryByRole('link', { name: /agent/i })).not.toBeInTheDocument()
  })

  it('keeps staff away from the agent pages even by URL', async () => {
    mockApi(backend([staff]))
    renderApp({ path: '/agents', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
  })
})

describe('the agent overview', () => {
  it('lists agents with their tools, risk tiers and why one is unavailable', async () => {
    mockApi(backend([manager]))
    renderApp({ path: '/agents', client: signedIn() })
    const card = await screen.findByRole('listitem', { name: 'Inventory Agent' })
    expect(within(card).getByText(/Inventory stock snapshot/)).toBeInTheDocument()
    expect(within(card).getByText('Consequential')).toBeInTheDocument()
    const quality = screen.getByRole('listitem', { name: 'Quality Agent' })
    expect(within(quality).getByText('Not enabled for your organization. An owner can enable it.')).toBeInTheDocument()
    expect(within(quality).getByText('Advisory')).toBeInTheDocument()
    expect(within(quality).getByText('Only an owner can enable or disable agents.')).toBeInTheDocument()
    expect(within(quality).queryByRole('button', { name: /enable/i })).not.toBeInTheDocument()
  })

  it('lets only an owner enable an agent and tells the server exactly that', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/agents/quality/enablement`]: ({ body }: { body: unknown }) =>
          new Response(JSON.stringify({ agent_key: 'quality', enabled: (body as { enabled: boolean }).enabled }), {
            status: 200,
          }),
      }),
    )
    const { user } = renderApp({ path: '/agents', client: signedIn() })
    const quality = await screen.findByRole('listitem', { name: 'Quality Agent' })
    await user.click(within(quality).getByRole('button', { name: 'Enable for my organization' }))
    await waitFor(() => expect(calls(spy, `${BASE}/agents/quality/enablement`, 'PUT')).toHaveLength(1))
    expect(JSON.parse(String(calls(spy, `${BASE}/agents/quality/enablement`, 'PUT')[0]?.[1]?.body))).toEqual({
      enabled: true,
    })
  })

  it('says so when the global kill switch is on', async () => {
    mockApi(
      backend([manager], {
        [`${BASE}/agents`]: [
          agent({ kill_switch_active: true, available: false, unavailable_reason: 'global_kill_switch' }),
        ],
      }),
    )
    renderApp({ path: '/agents', client: signedIn() })
    expect(await screen.findByText('The global kill switch is on: no agent can run.')).toBeInTheDocument()
    expect(screen.getAllByText('All agents are switched off for the whole system.').length).toBeGreaterThan(0)
  })

  it('shows an honest empty state when no agents are registered', async () => {
    mockApi(backend([manager], { [`${BASE}/agents`]: [] }))
    renderApp({ path: '/agents', client: signedIn() })
    expect(await screen.findByText('No agents are registered.')).toBeInTheDocument()
  })

  it('shows a load failure with a retry', async () => {
    mockApi(backend([manager], { [`${BASE}/agents`]: () => errorResponse(500, 'internal_error') }))
    renderApp({ path: '/agents', client: signedIn() })
    expect(await screen.findByText('The agents could not be loaded.')).toBeInTheDocument()
  })
})

describe('running an agent', () => {
  it('validates the input before asking the server, then starts one run with an idempotency key and opens it', async () => {
    const created = run({ status: 'pending', result: null, tool_calls: [] })
    const done = run()
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/branches/${BRANCH_1}/agent-runs`]: () => new Response(JSON.stringify(created), { status: 201 }),
        [`${BASE}/agent-runs/run-1/execute`]: done,
        [`${BASE}/agent-runs/run-1`]: done,
      }),
    )
    const { user } = renderApp({ path: '/agents', client: signedIn() })
    await screen.findByRole('listitem', { name: 'Inventory Agent' })
    await user.selectOptions(screen.getByLabelText('Agent'), 'inventory')
    const days = screen.getByLabelText('Window Days')
    await user.clear(days)
    await user.type(days, '3')
    await user.click(screen.getByRole('button', { name: 'Run agent' }))
    expect(await screen.findByText('Enter a value between 7 and 90.')).toBeInTheDocument()
    expect(calls(spy, `${BASE}/branches/${BRANCH_1}/agent-runs`, 'POST')).toHaveLength(0) // nothing sent

    await user.clear(days)
    await user.type(days, '14')
    await user.click(screen.getByRole('button', { name: 'Run agent' }))
    expect(await screen.findByText('1 of 3 products are at or below their threshold.')).toBeInTheDocument()
    const post = calls(spy, `${BASE}/branches/${BRANCH_1}/agent-runs`, 'POST')
    expect(post).toHaveLength(1)
    expect(JSON.parse(String(post[0]?.[1]?.body))).toEqual({
      agent_key: 'inventory',
      input: { window_days: 14, include_unusual_stock: true },
    })
    expect(new Headers(post[0]?.[1]?.headers).get('Idempotency-Key')).toMatch(/^ui-/)
    expect(calls(spy, `${BASE}/agent-runs/run-1/execute`, 'POST')).toHaveLength(1)
  })

  it('only offers agents that are available, and never sends a role, branch permission or identity', async () => {
    const spy = mockApi(backend([manager]))
    const { user } = renderApp({ path: '/agents', client: signedIn() })
    await screen.findByRole('listitem', { name: 'Inventory Agent' })
    const select = screen.getByLabelText('Agent')
    expect(within(select).queryByRole('option', { name: 'Quality Agent' })).not.toBeInTheDocument()
    await user.selectOptions(select, 'inventory')
    expect(screen.queryByLabelText(/role|permission|organization|user/i)).not.toBeInTheDocument()
    expect(spy).toHaveBeenCalled()
  })

  it('shows the refusal when the server says the agent is disabled', async () => {
    mockApi(
      backend([manager], {
        [`${BASE}/branches/${BRANCH_1}/agent-runs`]: () => errorResponse(409, 'agent_disabled'),
      }),
    )
    const { user } = renderApp({ path: '/agents', client: signedIn() })
    await screen.findByRole('listitem', { name: 'Inventory Agent' })
    await user.selectOptions(screen.getByLabelText('Agent'), 'inventory')
    await user.click(screen.getByRole('button', { name: 'Run agent' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})

describe('a run', () => {
  it('shows summary, freshness, limitations and the evidence behind each recommendation', async () => {
    mockApi(backend([manager], { [`${BASE}/agent-runs/run-1`]: run() }))
    renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText('1 of 3 products are at or below their threshold.')).toBeInTheDocument()
    expect(screen.getByText('Partial')).toBeInTheDocument()
    expect(screen.getByText(/Data as of/)).toBeInTheDocument()
    expect(
      screen.getByText('Supplier lead times are not recorded, so no reorder quantity is suggested.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Test Shampoo — 8.000 piece')).toBeInTheDocument()
    expect(
      screen.getByText('Current stock 8.000 piece is at or below the configured threshold 50.000.'),
    ).toBeInTheDocument()
    expect(screen.getByText(/Too few movements/)).toBeInTheDocument()
    expect(screen.getByText(/purchasing rights should decide/)).toBeInTheDocument()
    expect(screen.getByText('inventory.stock_snapshot — succeeded')).toBeInTheDocument()
  })

  it('does not claim success for a failed run and offers a retry', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/agent-runs/run-1`]: run({
          status: 'failed',
          result: null,
          error_code: 'agent_error',
          error_message: 'The agent failed unexpectedly.',
        }),
        [`${BASE}/agent-runs/run-1/retry`]: run({ status: 'pending', result: null }),
      }),
    )
    const { user } = renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText(/This run failed \(agent_error\)/)).toBeInTheDocument()
    expect(screen.queryByText('Summary')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(calls(spy, `${BASE}/agent-runs/run-1/retry`, 'POST')).toHaveLength(1))
  })

  it('shows proposals of the run and blocks deciding them until the run has completed', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/agent-runs/run-1`]: run({ status: 'failed', result: null, proposals: [proposal()] }),
      }),
    )
    renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText('Review reorder of Test Shampoo')).toBeInTheDocument()
    expect(screen.getByText('Proposals can be decided only after the run has completed.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled()
  })

  it('shows which model produced the result, how long it took and every claim the system refused', async () => {
    const base = run()
    const withModel = run({
      result: {
        ...base.result!,
        reasoning: REASONING,
        low_stock: [
          {
            ...(base.result!.low_stock as Record<string, unknown>[])[0],
            analysis: {
              priority: 'high',
              note: 'Stock is well under the threshold.',
              uncertainty: '',
              confidence: 'medium',
              propose: true,
              source: 'model',
              draft: null,
            },
          },
        ],
      },
      llm_calls: [
        {
          attempt: 1,
          seq: 1,
          purpose: 'reason',
          provider: 'ollama',
          model: 'gemma3:4b',
          tier: 'default',
          external: false,
          outcome: 'succeeded',
          error_code: null,
          prompt_tokens: 410,
          completion_tokens: 120,
          ttft_ms: 640,
          total_ms: 7300,
          load_ms: 12,
          fallback_from: null,
          cost_micro_usd: null,
          note: null,
          created_at: '2026-11-20T10:00:00Z',
        },
      ],
    })
    mockApi(backend([manager], { [`${BASE}/agent-runs/run-1`]: withModel }))
    const { user } = renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText('Stock is well under the threshold.')).toBeInTheDocument()
    expect(screen.getByText('Priority high')).toBeInTheDocument()
    await user.click(screen.getByText('How this was produced'))
    const panel = screen.getByTestId('reasoning')
    expect(within(panel).getByText('gemma3:4b')).toBeInTheDocument()
    expect(within(panel).getByText('7300 ms')).toBeInTheDocument()
    expect(within(panel).getByText(/A figure the data does not contain \(73\)/)).toBeInTheDocument()
    expect(screen.getByText(/Reason — ollama gemma3:4b — Succeeded — 7300 ms/)).toBeInTheDocument()
  })

  it('says plainly when no model was needed, and when the shown text is the system’s own', async () => {
    const base = run()
    const skipped = run({
      result: {
        ...base.result!,
        reasoning: { ...REASONING, mode: 'skipped_no_candidates', provider: null, model: null, calls: 0, issues: [] },
      },
    })
    mockApi(backend([manager], { [`${BASE}/agent-runs/run-1`]: skipped }))
    const { user } = renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    await user.click(await screen.findByText('How this was produced'))
    expect(screen.getByText(/no model was called/)).toBeInTheDocument()
  })

  it('translates a language-model failure into an honest message and still offers a retry', async () => {
    mockApi(
      backend([manager], {
        [`${BASE}/agent-runs/run-1`]: run({ status: 'failed', result: null, error_code: 'llm_unavailable' }),
      }),
    )
    renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText(/No language model could answer right now/)).toBeInTheDocument()
    expect(screen.getByText(/Nothing was guessed/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('shows an unsupported request as unsupported, not as a result', async () => {
    const unsupported = run({
      agent_key: 'orchestrator',
      result: {
        agent: 'orchestrator',
        outcome: 'unsupported',
        summary: 'No agent can answer that request.',
        note: 'Proposals are recommendations only.',
        invoked: [],
        conflicts: [],
        results: {},
        limitations: [],
        reasoning: REASONING,
      },
    })
    mockApi(backend([manager], { [`${BASE}/agent-runs/run-1`]: unsupported }))
    renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText(/Nothing was started\./)).toBeInTheDocument()
  })

  it('shows the orchestrator’s next steps', async () => {
    const result = {
      agent: 'orchestrator',
      outcome: 'complete' as const,
      summary: 'Reviewed: inventory.',
      next_steps: ['A person reviews the proposals.'],
      note: 'Proposals are recommendations only.',
      invoked: [],
      conflicts: [],
      results: {},
      limitations: [],
    }
    mockApi(backend([manager], { [`${BASE}/agent-runs/run-1`]: run({ agent_key: 'orchestrator', result }) }))
    renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText('A person reviews the proposals.')).toBeInTheDocument()
    expect(screen.getByText('Suggested next steps')).toBeInTheDocument()
  })

  it('renders an orchestrator run with the agents it used and what could not be covered', async () => {
    const orchestrated = run({
      agent_key: 'orchestrator',
      result: {
        agent: 'orchestrator',
        outcome: 'partial',
        summary: '[inventory] ok',
        note: 'Proposals are recommendations only.',
        invoked: [
          { agent: 'inventory', why: 'stock is part of a briefing', status: 'completed', reason: null },
          { agent: 'quality', why: 'trends are part of a briefing', status: 'skipped', reason: 'agent_disabled' },
        ],
        conflicts: [
          { kind: 'x', description: 'Low stock coincides with scheduling pressure.', evidence: ['1 product low'] },
        ],
        limitations: [
          {
            code: 'agent_skipped',
            message: 'quality did not complete (agent_disabled); its part is missing from this briefing.',
          },
        ],
        results: {},
      },
    })
    mockApi(backend([manager], { [`${BASE}/agent-runs/run-1`]: orchestrated }))
    renderApp({ path: '/agents/runs/run-1', client: signedIn() })
    expect(await screen.findByText('Agents used')).toBeInTheDocument()
    expect(screen.getByText('Skipped', { exact: false })).toBeDefined()
    expect(screen.getByText(/agent_disabled/, { selector: 'p' })).toBeInTheDocument()
    expect(screen.getByText('Low stock coincides with scheduling pressure.')).toBeInTheDocument()
    expect(screen.getByText('Proposals are recommendations only.')).toBeInTheDocument()
  })
})

describe('agent proposals', () => {
  const list = (items: Proposal[]) => ({
    [`${BASE}/agent-proposals`]: { items, total: items.length, limit: 25, offset: 0 },
  })

  it('lets an approver approve with a note and records exactly that decision', async () => {
    const spy = mockApi(
      backend([owner], {
        ...list([proposal()]),
        [`${BASE}/agent-proposals/prop-1/approve`]: proposal({ status: 'approved' }),
      }),
    )
    const { user } = renderApp({ path: '/agents/proposals', client: signedIn() })
    expect(await screen.findByText('Review reorder of Test Shampoo')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Approve' }))
    expect(screen.getByText('This records your approval. The agent will not do anything.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Note (optional)'), 'looks right')
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(calls(spy, `${BASE}/agent-proposals/prop-1/approve`, 'POST')).toHaveLength(1))
    expect(JSON.parse(String(calls(spy, `${BASE}/agent-proposals/prop-1/approve`, 'POST')[0]?.[1]?.body))).toEqual({
      note: 'looks right',
    })
  })

  it('blocks approving your own consequential proposal but allows acknowledging your own advisory one', async () => {
    mockApi(
      backend([owner], {
        ...list([
          proposal({ id: 'own-c', summary: 'Own consequential', requested_by: 'profile-1' }),
          proposal({
            id: 'own-a',
            summary: 'Own advisory',
            requested_by: 'profile-1',
            risk: 'advisory',
            required_permission: null,
            action_key: 'quality.pattern_review',
          }),
        ]),
      }),
    )
    renderApp({ path: '/agents/proposals', client: signedIn() })
    const consequential = (await screen.findByText('Own consequential')).closest('li')!
    expect(within(consequential).getByText('A different authorized person must approve this one.')).toBeInTheDocument()
    expect(within(consequential).getByRole('button', { name: 'Approve' })).toBeDisabled()
    const advisory = screen.getByText('Own advisory').closest('li')!
    expect(
      within(advisory).getByText('You started this run; you may acknowledge your own advisory proposal.'),
    ).toBeInTheDocument()
    expect(within(advisory).getByRole('button', { name: 'Approve' })).toBeEnabled()
  })

  it('does not offer a decision to someone who lacks the action permission', async () => {
    const limited = membership('branch_manager', BRANCH_1, [...BASIC, ...AGENT_RUN, 'agent.approve'])
    mockApi(backend([limited], list([proposal()])))
    renderApp({ path: '/agents/proposals', client: signedIn() })
    const card = (await screen.findByText('Review reorder of Test Shampoo')).closest('li')!
    expect(within(card).getByText('You do not hold the right needed to decide this proposal.')).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Reject' })).toBeDisabled()
  })

  it('keeps the server in charge: a refused decision stays visible in the dialog', async () => {
    mockApi(
      backend([owner], {
        ...list([proposal()]),
        [`${BASE}/agent-proposals/prop-1/reject`]: () => errorResponse(403, 'proposal_decision_denied'),
      }),
    )
    const { user } = renderApp({ path: '/agents/proposals', client: signedIn() })
    await screen.findByText('Review reorder of Test Shampoo')
    await user.click(screen.getByRole('button', { name: 'Reject' }))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reject' }))
    expect(await within(screen.getByRole('dialog')).findByRole('alert')).toBeInTheDocument()
  })

  it('shows an honest empty state', async () => {
    mockApi(backend([owner], list([])))
    renderApp({ path: '/agents/proposals', client: signedIn() })
    expect(await screen.findByText('No proposals are waiting.')).toBeInTheDocument()
  })

  it('is closed to someone who cannot approve, even by URL', async () => {
    const runner = membership('branch_manager', BRANCH_1, [...BASIC, ...AGENT_RUN])
    mockApi(backend([runner], list([proposal()])))
    renderApp({ path: '/agents/proposals', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
  })
})

describe('the input form helpers', () => {
  it('starts from the declared defaults and builds only valid, typed input', () => {
    const values = initialValues(INVENTORY_SCHEMA)
    expect(buildInput(INVENTORY_SCHEMA, values)).toEqual({
      input: { window_days: 30, include_unusual_stock: true },
      errors: {},
    })
    expect(buildInput(INVENTORY_SCHEMA, { ...values, window_days: '5' }).errors).toHaveProperty('window_days')
    expect(buildInput(INVENTORY_SCHEMA, { ...values, window_days: 'abc' }).errors.window_days?.key).toBe(
      'agents.run.mustBeNumber',
    )
    expect(buildInput(INVENTORY_SCHEMA, { ...values, window_days: '' }).input).toEqual({ include_unusual_stock: true }) // omitted: the server default applies
    expect(buildInput(null, {})).toEqual({ input: {}, errors: {} })
  })

  it('checks dates and enums without inventing values', () => {
    const schema = {
      properties: {
        start_date: { anyOf: [{ type: 'string', format: 'date' }, { type: 'null' }], title: 'Start Date' },
        goal: { enum: ['a', 'b'], title: 'Goal' },
      },
      required: ['goal'],
    }
    expect(buildInput(schema, { start_date: 'not-a-date', goal: 'a' }).errors).toHaveProperty('start_date')
    expect(buildInput(schema, { start_date: '2031-03-03', goal: 'a' }).input).toEqual({
      start_date: '2031-03-03',
      goal: 'a',
    })
    expect(buildInput(schema, { start_date: '', goal: '' }).errors).toHaveProperty('goal')
  })
  it('treats an optional choice as optional and asks the orchestrator for a goal or a request', () => {
    const schema = {
      properties: {
        goal: {
          anyOf: [{ enum: ['branch_briefing', 'inventory_review'], type: 'string' }, { type: 'null' }],
          title: 'Goal',
        },
        request: { anyOf: [{ type: 'string', maxLength: 500 }, { type: 'null' }], title: 'Request' },
      },
    }
    expect(buildInput(schema, { goal: '', request: '' }).errors.request?.key).toBe('agents.run.goalOrRequest')
    expect(buildInput(schema, { goal: 'branch_briefing', request: '' })).toEqual({
      input: { goal: 'branch_briefing' },
      errors: {},
    })
    expect(buildInput(schema, { goal: '', request: 'How is stock?' })).toEqual({
      input: { request: 'How is stock?' },
      errors: {},
    })
  })
})
