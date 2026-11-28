import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  BRANCH_1,
  ORG_ID,
  SESSION,
  branchPage,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'
import type { Proposal } from '@/types/agents'
import type { AgentKpis, CaseDetail, ShelfPhotoDetail } from '@/types/demo'

// STUBBED API: these tests prove what each demo screen shows and asks of the server; the backend tests prove the rules.
const BASE = `/api/v1/organizations/${ORG_ID}`
const BR = `${BASE}/branches/${BRANCH_1}`
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const BASIC = ['organization.read', 'branch.read']
const manager = membership('branch_manager', BRANCH_1, [
  ...BASIC,
  'agent.read',
  'agent.run',
  'agent.approve',
  'inventory.read',
  'inventory.adjust',
])
const staff = membership('staff', BRANCH_1, [...BASIC])
const signedIn = () => makeAuthClient(SESSION)

const backend = (extra: Record<string, unknown> = {}, who = [manager]) => ({
  '/api/v1/me': makeMe(who),
  [`${BASE}/branches`]: branchPage([B1]),
  ...extra,
})
const calls = (spy: ReturnType<typeof mockApi>, path: string, method: string) =>
  spy.mock.calls.filter(
    ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
  )

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const CASE: CaseDetail = {
  id: 'case-1',
  branch_id: BRANCH_1,
  scenario: 'S2',
  title: 'Stylist away with bookings',
  status: 'ready',
  detected_at: '2026-11-20T10:00:00Z',
  started_at: '2026-11-20T10:01:00Z',
  finished_at: '2026-11-20T10:01:30Z',
  findings: { staff_name: 'Asha', appointment_count: 2, appointments: [{ starts_at: 'x' }] },
  steps: [
    {
      position: 1,
      agent_key: 'orchestrator',
      reason: 'routes the case to the relevant agents',
      status: 'completed',
      run_id: 'run-1',
      started_at: null,
      finished_at: null,
      error_code: null,
      children: [
        {
          agent_key: 'scheduling',
          status: 'completed',
          run_id: 'run-2',
          started_at: null,
          finished_at: null,
          error_code: null,
          case_reasoning: {
            summary: 'Two bookings need cover.',
            draft_status: 'DRAFT for owner approval',
            items: [
              {
                ref: 'c1',
                kind: 'cover',
                priority: 'high',
                note: 'Cover the 10:00 booking first',
                uncertainty: '',
                draft: 'Hello, your stylist has changed.',
                source: 'model',
              },
            ],
          },
        },
      ],
    },
  ],
  proposals: [
    {
      id: 'prop-1',
      action_key: 'scheduling.reassign_booking',
      summary: 'Move the 10:00 booking to Meera',
      status: 'pending',
      agent_key: 'scheduling',
    },
  ],
  oversight: {
    scenario: 'S2',
    routing: [{ agent: 'scheduling', why: 'owns bookings and availability' }],
    conflicts: [
      {
        kind: 'no_cover_vs_customer_notice',
        agents: ['scheduling', 'customer_experience'],
        description: 'Some bookings have no free stylist.',
        evidence: ['1 booking(s) without a free stylist'],
        resolution: 'human_decision_required',
      },
    ],
    escalations: [{ code: 'no_cover', to: 'Manager', detail: 'One booking has nobody free.' }],
    trace: [
      { n: 1, actor: 'orchestrator', event: 'routed', detail: 'Routed to scheduling' },
      { n: 2, actor: 'orchestrator', event: 'escalated', detail: 'No cover for one booking' },
    ],
  },
}

const KPIS: AgentKpis = {
  cases: { total: 4, by_scenario: { S1: { ready: 1 }, S2: { open: 1, ready: 2 } } },
  proposals: { total: 5, pending: 1, approved: 3, rejected: 1, executed: 2, approval_rate: 0.75 },
  timing: { cases_with_recommendation: 3, median_seconds: 12.5, max_seconds: 30 },
  routing: { proposals: 5, as_designed: 5, rate: 1 },
  safety: { duplicate_executions: 0, unauthorized_decisions: 0, denied_tool_calls: 2 },
  model: { calls: 9, fallbacks_or_failures: 1, mean_ms: 4200, external_calls: 0 },
}

describe('demo navigation follows permissions', () => {
  it('shows cases, shelf photos and KPIs to a manager and nothing to plain staff', async () => {
    mockApi(backend())
    renderApp({ path: '/branch', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'Cases' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Shelf photos' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'KPIs' })).toBeInTheDocument()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend({}, [staff]))
    renderApp({ path: '/staff', client: signedIn() })
    const staffNav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(staffNav).queryByRole('link', { name: 'Cases' })).not.toBeInTheDocument()
    expect(within(staffNav).queryByRole('link', { name: 'KPIs' })).not.toBeInTheDocument()
  })

  it('keeps staff away from the demo screens even by URL', async () => {
    mockApi(backend({}, [staff]))
    renderApp({ path: '/kpis', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
  })
})

describe('scenario cases', () => {
  it('lists cases and filters by scenario on the server', async () => {
    const spy = mockApi(
      backend({
        [`${BASE}/scenario-cases`]: [
          {
            id: 'case-1',
            branch_id: BRANCH_1,
            scenario: 'S2',
            title: 'Stylist away with bookings',
            status: 'ready',
            detected_at: '2026-11-20T10:00:00Z',
            started_at: null,
            finished_at: null,
          },
        ],
      }),
    )
    const { user } = renderApp({ path: '/cases', client: signedIn() })
    expect(await screen.findByText('Stylist away with bookings')).toBeInTheDocument()
    expect(screen.getByText('Recommendations ready')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Scenario'), 'S2')
    await waitFor(() =>
      expect(spy.mock.calls.some(([input]) => new URL(String(input)).searchParams.get('scenario') === 'S2')).toBe(true),
    )
  })

  it('shows the code findings, agent progress, the model part and the Orchestrator trace', async () => {
    mockApi(backend({ [`${BASE}/scenario-cases/case-1`]: CASE }))
    renderApp({ path: '/cases/case-1', client: signedIn() })
    expect(await screen.findByText('What the code found')).toBeInTheDocument()
    expect(screen.getByText('Asha')).toBeInTheDocument()
    // per-agent progress: the Orchestrator step and the agent it asked
    const progress = screen.getByRole('region', { name: 'Agent progress' })
    expect(within(progress).getAllByText('Orchestrator').length).toBeGreaterThan(0)
    expect(within(progress).getByText('Scheduling')).toBeInTheDocument()
    // the model's part is labelled as ranking, wording and drafts only, and the draft says it is a draft
    expect(within(progress).getByText('Cover the 10:00 booking first')).toBeInTheDocument()
    expect(within(progress).getByText(/Hello, your stylist has changed\./)).toBeInTheDocument()
    expect(within(progress).getByText('DRAFT for owner approval')).toBeInTheDocument()
    // oversight: routing, conflict, escalation and the numbered trace
    const oversight = screen.getByRole('region', { name: 'Orchestrator oversight' })
    expect(within(oversight).getByText('owns bookings and availability', { exact: false })).toBeInTheDocument()
    expect(within(oversight).getByText('Some bookings have no free stylist.')).toBeInTheDocument()
    expect(within(oversight).getByText('To Manager')).toBeInTheDocument()
    expect(within(oversight).getByText('Routed to scheduling')).toBeInTheDocument()
    expect(within(oversight).getByText('No cover for one booking')).toBeInTheDocument()
    // the proposal is listed and sends the person to Approvals
    expect(screen.getByText('Move the 10:00 booking to Meera')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Decide and execute in Approvals' })).toHaveAttribute(
      'href',
      '/agents/proposals',
    )
  })

  it('starts an open case once and offers nothing without the run right', async () => {
    const open: CaseDetail = { ...CASE, status: 'open', steps: [], proposals: [], oversight: null }
    const spy = mockApi(
      backend({
        [`${BASE}/scenario-cases/case-1`]: open,
        [`${BASE}/scenario-cases/case-1/start`]: () => new Response(JSON.stringify(open), { status: 202 }),
      }),
    )
    const { user } = renderApp({ path: '/cases/case-1', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Start the agents' }))
    await waitFor(() => expect(calls(spy, `${BASE}/scenario-cases/case-1/start`, 'POST')).toHaveLength(1))
    expect(screen.getByText('No trace yet. It appears when the Orchestrator has run.')).toBeInTheDocument()
    cleanup()
    vi.restoreAllMocks()
    const reader = membership('branch_manager', BRANCH_1, [...BASIC, 'agent.read'])
    mockApi(backend({ [`${BASE}/scenario-cases/case-1`]: open }, [reader]))
    renderApp({ path: '/cases/case-1', client: signedIn() })
    await screen.findByText('What the code found')
    expect(screen.queryByRole('button', { name: 'Start the agents' })).not.toBeInTheDocument()
  })
})

const PHOTO: ShelfPhotoDetail = {
  id: 'photo-1',
  branch_id: BRANCH_1,
  status: 'done',
  reject_reason: null,
  error_code: null,
  quality: { ok: true },
  model_version: 'detector/1',
  uploaded_at: '2026-11-20T10:00:00Z',
  processed_at: '2026-11-20T10:00:05Z',
  retain_until: '2026-12-20T10:00:00Z',
  deleted_at: null,
  note: 'A shelf count is evidence, not total stock.',
  observations: [
    {
      observation_id: 'o1',
      zone_id: 'z1',
      zone_name: 'Left shelf',
      product_id: 'p1',
      product_name: 'Colour Tube',
      counted_units: 4,
      mean_score: 0.91,
      boxes: [],
      verified_units: null,
      model_version: 'detector/1',
      ledger_quantity: '10',
    },
    {
      observation_id: 'o2',
      zone_id: 'z2',
      zone_name: 'Right shelf',
      product_id: 'p2',
      product_name: 'Shampoo',
      counted_units: 6,
      mean_score: null,
      boxes: [],
      verified_units: 6,
      model_version: 'detector/1',
      ledger_quantity: '6',
    },
  ],
}

describe('shelf photos and counts', () => {
  it('lists zones and photos, says plainly when nothing is verified, and uploads the raw bytes', async () => {
    const spy = mockApi(
      backend({
        [`${BR}/shelf-zones`]: [
          { id: 'z1', product_id: 'p1', name: 'Left shelf', x0: '0', y0: '0', x1: '0.5', y1: '1' },
        ],
        [`${BASE}/branches/${BRANCH_1}/products`]: { items: [], total: 0, limit: 200, offset: 0 },
        [`${BASE}/products`]: { items: [], total: 0, limit: 200, offset: 0 },
        [`${BR}/shelf-photos`]: ({ method }: { method: string }) =>
          method === 'POST'
            ? new Response(JSON.stringify({ ...PHOTO, status: 'queued' }), { status: 202 })
            : new Response(JSON.stringify([{ ...PHOTO, observations: undefined }]), { status: 200 }),
        [`${BR}/shelf-vision/accuracy`]: {
          verified: 0,
          unverified: 2,
          verified_share: 0,
          confirmed: 0,
          corrected: 0,
          correction_rate: null,
          within_one_rate: null,
          mean_absolute_error: 0,
          target_within_one: 0.9,
        },
      }),
    )
    renderApp({ path: '/shelf', client: signedIn() })
    expect(await screen.findByText('Left shelf')).toBeInTheDocument()
    expect(await screen.findByText('Counted')).toBeInTheDocument()
    expect(
      screen.getByText('No count has been verified by a person yet, so accuracy cannot be measured.'),
    ).toBeInTheDocument()
    const file = new File([new Uint8Array([255, 216, 255])], 'shelf.jpg', { type: 'image/jpeg' })
    fireEvent.change(screen.getByLabelText('Photo file'), { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload and count' }))
    await waitFor(() => expect(calls(spy, `${BR}/shelf-photos`, 'POST')).toHaveLength(1))
    const sent = calls(spy, `${BR}/shelf-photos`, 'POST')[0]?.[1]
    expect(new Headers(sent?.headers).get('Content-Type')).toBe('application/octet-stream')
  })

  it('shows the count per zone next to the ledger, and which counts a person has verified', async () => {
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined }))
    mockApi(
      backend({
        [`${BR}/shelf-photos/photo-1`]: PHOTO,
        [`${BR}/shelf-photos/photo-1/image`]: () => new Response(new Blob(['x']), { status: 200 }),
      }),
    )
    renderApp({ path: '/shelf/photos/photo-1', client: signedIn() })
    const rows = await screen.findAllByRole('row')
    const left = rows.find((r) => within(r).queryByText('Left shelf'))!
    expect(within(left).getByText('Not verified yet')).toBeInTheDocument()
    expect(within(left).getByText('10')).toBeInTheDocument()
    const right = rows.find((r) => within(r).queryByText('Right shelf'))!
    expect(within(right).getByText('Shampoo')).toBeInTheDocument()
    expect(screen.getByText('A shelf count is evidence, not total stock.')).toBeInTheDocument()
    vi.unstubAllGlobals()
  })
})

describe('the KPI dashboard', () => {
  const accuracy = {
    verified: 4,
    unverified: 1,
    verified_share: 0.8,
    confirmed: 3,
    corrected: 1,
    correction_rate: 0.25,
    within_one_rate: 0.75,
    mean_absolute_error: 0.5,
    target_within_one: 0.9,
  }

  it('shows measured numbers, the true accuracy against the target, and zero unsafe actions', async () => {
    mockApi(backend({ [`${BASE}/agent-kpis`]: KPIS, [`${BR}/shelf-vision/accuracy`]: accuracy }))
    renderApp({ path: '/kpis', client: signedIn() })
    expect(await screen.findByText('Proposal approval rate')).toBeInTheDocument()
    const approval = screen.getByText('Proposal approval rate').parentElement!
    expect(within(approval).getByText('75%')).toBeInTheDocument()
    expect(screen.getByText('3 approved, 1 rejected')).toBeInTheDocument()
    expect(screen.getByText('12.5 s')).toBeInTheDocument()
    expect(screen.getByText('100%')).toBeInTheDocument()
    const duplicates = screen.getByText('Duplicate actions').parentElement!
    expect(within(duplicates).getByText('0')).toHaveAttribute('data-tone', 'good')
    // the real accuracy is shown even though it is below the 90% target
    expect(await screen.findByText(/target 90%/)).toBeInTheDocument()
    expect(screen.getByText('75%', { selector: 'dd' })).toBeInTheDocument()
  })

  it('shows dashes, not made-up values, when nothing has happened yet', async () => {
    const empty: AgentKpis = {
      cases: { total: 0, by_scenario: {} },
      proposals: { total: 0, pending: 0, approved: 0, rejected: 0, executed: 0, approval_rate: null },
      timing: { cases_with_recommendation: 0, median_seconds: null, max_seconds: null },
      routing: { proposals: 0, as_designed: 0, rate: null },
      safety: { duplicate_executions: 0, unauthorized_decisions: 0, denied_tool_calls: 0 },
      model: { calls: 0, fallbacks_or_failures: 0, mean_ms: 0, external_calls: 0 },
    }
    mockApi(
      backend({
        [`${BASE}/agent-kpis`]: empty,
        [`${BR}/shelf-vision/accuracy`]: { ...accuracy, verified: 0, unverified: 0, within_one_rate: null },
      }),
    )
    renderApp({ path: '/kpis', client: signedIn() })
    const approval = (await screen.findByText('Proposal approval rate')).parentElement!
    expect(within(approval).getByText('—')).toBeInTheDocument()
    const routing = screen.getByText('Proposals from the designed agent').parentElement!
    expect(within(routing).getByText('—')).toBeInTheDocument()
    expect(
      await screen.findByText('No count has been verified by a person yet, so accuracy cannot be measured.'),
    ).toBeInTheDocument()
  })
})

describe('approvals with execution', () => {
  const proposal = (over: Partial<Proposal> = {}): Proposal => ({
    id: 'prop-1',
    organization_id: ORG_ID,
    branch_id: BRANCH_1,
    run_id: 'run-1',
    agent_key: 'scheduling',
    action_key: 'scheduling.reassign_booking',
    summary: 'Move the 10:00 booking to Meera',
    payload: { candidate_staff_ids: ['staff-2'] },
    required_permission: 'appointment.assign',
    risk: 'consequential',
    status: 'pending',
    requested_by: 'profile-1',
    decided_by: null,
    decided_at: null,
    decision_note: null,
    created_at: '2026-11-20T10:00:00Z',
    ...over,
  })
  const page = (items: Proposal[]) => ({ items, total: items.length, limit: 25, offset: 0 })
  const assigner = membership('branch_manager', BRANCH_1, [
    ...BASIC,
    'agent.read',
    'agent.run',
    'agent.approve',
    'appointment.assign',
    'inventory.purchase.create',
  ])

  it('lets the Manager approve their own S2 proposal but not an own reorder', async () => {
    mockApi(
      backend(
        {
          [`${BASE}/agent-proposals`]: page([
            proposal(),
            proposal({
              id: 'prop-2',
              summary: 'Review reorder of Colour',
              action_key: 'inventory.reorder_review',
              agent_key: 'inventory',
              required_permission: 'inventory.purchase.create',
            }),
          ]),
        },
        [assigner],
      ),
    )
    renderApp({ path: '/agents/proposals', client: signedIn() })
    const own = (await screen.findByText('Move the 10:00 booking to Meera')).closest('li')!
    expect(within(own).getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(within(own).getByText(/you may approve your own proposal/)).toBeInTheDocument()
    const reorder = screen.getByText('Review reorder of Colour').closest('li')!
    expect(within(reorder).getByText('A different authorized person must approve this one.')).toBeInTheDocument()
  })

  it('carries out an approved proposal with exactly the parameters the person chose', async () => {
    const spy = mockApi(
      backend(
        {
          [`${BASE}/agent-proposals`]: page([proposal({ status: 'approved' })]),
          [`${BASE}/staff`]: {
            items: [
              { id: 'staff-2', full_name: 'Meera' },
              { id: 'staff-3', full_name: 'Not Offered' },
            ],
            total: 2,
            limit: 200,
            offset: 0,
          },
          [`${BASE}/agent-proposals/prop-1/execute`]: () =>
            new Response(JSON.stringify({ id: 'e1', status: 'succeeded', attempt: 1 }), { status: 201 }),
        },
        [assigner],
      ),
    )
    const { user } = renderApp({ path: '/agents/proposals', client: signedIn() })
    await user.selectOptions(await screen.findByLabelText('Show'), 'approved')
    const stylist = await screen.findByLabelText('New stylist')
    // only a stylist the proposal named as free can be chosen
    expect(within(stylist).queryByRole('option', { name: 'Not Offered' })).not.toBeInTheDocument()
    await user.selectOptions(stylist, 'staff-2')
    await user.click(screen.getByRole('button', { name: 'Carry out' }))
    await waitFor(() => expect(calls(spy, `${BASE}/agent-proposals/prop-1/execute`, 'POST')).toHaveLength(1))
    const body = JSON.parse(String(calls(spy, `${BASE}/agent-proposals/prop-1/execute`, 'POST')[0]?.[1]?.body))
    expect(body).toEqual({ parameters: { staff_id: 'staff-2' } })
    expect(await screen.findByText('Done.')).toBeInTheDocument()
  })
})
