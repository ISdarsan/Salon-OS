import { expect, test, type Page, type Route } from '@playwright/test'
import { API, BASE, BRANCH_ID, ORG_ID, signIn } from './support'

/**
 * The demo path in a real browser: a case opens, the person starts the agents, reads the Orchestrator's trace, approves
 * the proposal, carries it out, and the KPI page shows what was measured. As in the other browser tests the API is
 * stubbed inside the browser: this proves the browser workflow and the exact requests sent, not the server (pytest
 * covers the server, including each scenario end to end).
 */
const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-allow-methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
}
const MANAGER = [
  'organization.read',
  'branch.read',
  'staff.read',
  'agent.read',
  'agent.run',
  'agent.approve',
  'appointment.assign',
  'inventory.read',
  'inventory.adjust',
]
const CASE_ID = '00000000-0000-4000-8000-0000000000c9'
const PROPOSAL_ID = '00000000-0000-4000-8000-0000000000d9'
const STAYLIST = '00000000-0000-4000-8000-0000000000e9'
const OTHER = '00000000-0000-4000-8000-0000000000ea'

interface Sent {
  method: string
  path: string
  body: Record<string, unknown> | null
}

async function stub(page: Page) {
  const calls: Sent[] = []
  const state = { caseStatus: 'open', proposal: 'pending' }
  const detail = () => ({
    id: CASE_ID,
    branch_id: BRANCH_ID,
    scenario: 'S2',
    title: 'Stylist away with bookings',
    status: state.caseStatus,
    detected_at: '2026-11-20T10:00:00Z',
    started_at: state.caseStatus === 'open' ? null : '2026-11-20T10:01:00Z',
    finished_at: state.caseStatus === 'ready' ? '2026-11-20T10:01:20Z' : null,
    findings: { staff_name: 'Asha', appointment_count: 1 },
    steps:
      state.caseStatus === 'open'
        ? []
        : [
            {
              position: 1,
              agent_key: 'orchestrator',
              reason: 'routes the case to the relevant agents',
              status: 'completed',
              run_id: 'run-1',
              started_at: null,
              finished_at: null,
              error_code: null,
              children: [],
            },
          ],
    proposals:
      state.caseStatus === 'ready'
        ? [
            {
              id: PROPOSAL_ID,
              action_key: 'scheduling.reassign_booking',
              summary: 'Move the 10:00 booking to Meera',
              status: state.proposal,
              agent_key: 'scheduling',
            },
          ]
        : [],
    oversight:
      state.caseStatus === 'ready'
        ? {
            scenario: 'S2',
            routing: [{ agent: 'scheduling', why: 'owns bookings and availability' }],
            conflicts: [],
            escalations: [{ code: 'no_cover', to: 'Manager', detail: 'One booking has nobody free.' }],
            trace: [{ n: 1, actor: 'orchestrator', event: 'routed', detail: 'Routed to scheduling' }],
          }
        : null,
  })
  const proposal = () => ({
    id: PROPOSAL_ID,
    organization_id: ORG_ID,
    branch_id: BRANCH_ID,
    run_id: 'run-1',
    agent_key: 'scheduling',
    action_key: 'scheduling.reassign_booking',
    summary: 'Move the 10:00 booking to Meera',
    payload: { candidate_staff_ids: [STAYLIST] },
    required_permission: 'appointment.assign',
    risk: 'consequential',
    status: state.proposal,
    requested_by: 'profile-1', // the signed-in person started the case: allowed to decide it for this action
    decided_by: state.proposal === 'pending' ? null : 'profile-1',
    decided_at: state.proposal === 'pending' ? null : '2026-11-20T10:02:00Z',
    decision_note: null,
    created_at: '2026-11-20T10:01:10Z',
  })
  const branch = {
    id: BRANCH_ID,
    organization_id: ORG_ID,
    name: 'First Test Branch',
    branch_code: 'T1',
    address: null,
    city: 'Testville',
    state: null,
    country: null,
    status: 'active',
    timezone: 'Asia/Kolkata',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
  const kpis = () => ({
    cases: { total: 1, by_scenario: { S2: { [state.caseStatus]: 1 } } },
    proposals: {
      total: 1,
      pending: state.proposal === 'pending' ? 1 : 0,
      approved: state.proposal === 'approved' ? 1 : 0,
      rejected: 0,
      executed: state.proposal === 'approved' ? 1 : 0,
      approval_rate: state.proposal === 'approved' ? 1 : null,
    },
    timing: { cases_with_recommendation: 1, median_seconds: 10, max_seconds: 10 },
    routing: { proposals: 1, as_designed: 1, rate: 1 },
    safety: { duplicate_executions: 0, unauthorized_decisions: 0, denied_tool_calls: 0 },
    model: { calls: 3, fallbacks_or_failures: 0, mean_ms: 4000, external_calls: 0 },
  })
  await page.route(`${API}/**`, async (route: Route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: CORS })
    const url = new URL(request.url())
    let body: Record<string, unknown> | null = null
    try {
      body = request.postDataJSON() as Record<string, unknown> | null
    } catch {
      body = null
    }
    calls.push({ method: request.method(), path: url.pathname, body })
    const reply = (status: number, json: unknown) => route.fulfill({ status, headers: CORS, json })
    const path = url.pathname
    if (path === '/api/v1/me')
      return reply(200, {
        profile: { id: 'profile-1', full_name: 'Test Manager', email: 'manager@example.test' },
        organizations: [{ id: ORG_ID, name: 'Test Organization', slug: 'test-org', status: 'active' }],
        memberships: [
          { organization_id: ORG_ID, branch_id: BRANCH_ID, role_key: 'branch_manager', permissions: MANAGER },
        ],
      })
    if (path === `${BASE}/branches`) return reply(200, { items: [branch], total: 1, limit: 25, offset: 0 })
    if (path === `${BASE}/notifications`) return reply(200, { items: [], total: 0, limit: 25, offset: 0 })
    if (path === `${BASE}/scenario-cases`) return reply(200, [{ ...detail(), steps: undefined }])
    if (path === `${BASE}/scenario-cases/${CASE_ID}`) return reply(200, detail())
    if (path === `${BASE}/scenario-cases/${CASE_ID}/start`) {
      state.caseStatus = 'ready' // the worker has finished by the time the page refreshes
      return reply(202, { ...detail(), steps: undefined })
    }
    if (path === `${BASE}/agent-proposals`) {
      const wanted = url.searchParams.get('status')
      return reply(200, {
        items: wanted === state.proposal ? [proposal()] : [],
        total: wanted === state.proposal ? 1 : 0,
        limit: 25,
        offset: 0,
      })
    }
    if (path === `${BASE}/agent-proposals/${PROPOSAL_ID}/approve`) {
      state.proposal = 'approved'
      return reply(200, proposal())
    }
    if (path === `${BASE}/agent-proposals/${PROPOSAL_ID}/execute`)
      return reply(201, { id: 'e1', status: 'succeeded', result_type: 'appointment', attempt: 1 })
    if (path === `${BASE}/staff`)
      return reply(200, {
        items: [
          { id: STAYLIST, full_name: 'Meera' },
          { id: OTHER, full_name: 'Not Offered' },
        ],
        total: 2,
        limit: 200,
        offset: 0,
      })
    if (path === `${BASE}/agent-kpis`) return reply(200, kpis())
    if (path === `${BASE}/branches/${BRANCH_ID}/shelf-vision/accuracy`)
      return reply(200, {
        verified: 0,
        unverified: 0,
        verified_share: null,
        confirmed: 0,
        corrected: 0,
        correction_rate: null,
        within_one_rate: null,
        mean_absolute_error: 0,
        target_within_one: 0.9,
      })
    return reply(404, { error: { code: 'not_found', message: 'No stub', request_id: 'e2e' } })
  })
  return { sent: (method: string, path: string) => calls.filter((c) => c.method === method && c.path === path) }
}

test.describe('the demo path in the browser', () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page)
  })

  test('open a case, start the agents, read the trace, approve, carry out, see the KPIs', async ({ page }) => {
    const api = await stub(page)
    await page.goto('/cases')
    await page.getByRole('link', { name: 'Open case' }).click()
    await expect(page.getByText('What the code found')).toBeVisible()
    await expect(page.getByText('No trace yet. It appears when the Orchestrator has run.')).toBeVisible()

    await page.getByRole('button', { name: 'Start the agents' }).click()
    await expect.poll(() => api.sent('POST', `${BASE}/scenario-cases/${CASE_ID}/start`).length).toBe(1)
    const oversight = page.getByRole('region', { name: 'Orchestrator oversight' })
    await expect(oversight.getByText('Routed to scheduling')).toBeVisible()
    await expect(oversight.getByText('To Manager')).toBeVisible()
    await expect(page.getByText('Move the 10:00 booking to Meera')).toBeVisible()

    await page.getByRole('link', { name: 'Decide and execute in Approvals' }).click()
    const card = page.getByRole('listitem').filter({ hasText: 'Move the 10:00 booking to Meera' })
    await expect(card.getByText(/you may approve your own proposal/)).toBeVisible()
    await card.getByRole('button', { name: 'Approve' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
    await expect.poll(() => api.sent('POST', `${BASE}/agent-proposals/${PROPOSAL_ID}/approve`).length).toBe(1)

    await page.getByLabel('Show').selectOption('approved')
    const approved = page.getByRole('listitem').filter({ hasText: 'Move the 10:00 booking to Meera' })
    const stylist = approved.getByLabel('New stylist')
    await expect(stylist.getByRole('option', { name: 'Not Offered' })).toHaveCount(0)
    await stylist.selectOption(STAYLIST)
    await approved.getByRole('button', { name: 'Carry out' }).click()
    await expect(approved.getByText('Done.')).toBeVisible()
    expect(api.sent('POST', `${BASE}/agent-proposals/${PROPOSAL_ID}/execute`)[0]?.body).toEqual({
      parameters: { staff_id: STAYLIST },
    })

    await page.goto('/kpis')
    await expect(page.getByText('Proposal approval rate')).toBeVisible()
    await expect(page.getByText('Duplicate actions')).toBeVisible()
  })
})
