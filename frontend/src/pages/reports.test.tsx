import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { LineChart, Sparkline, StackedBar } from '@/components/reports/Charts'
import { formatChange, formatValue, geometry } from '@/components/reports/format'
import { isoDate, periodProblem, presetRange } from '@/components/reports/periods'
import { reportPath } from '@/services/reportsService'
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
import type { InsightsResult, ReportResult, ReportTable } from '@/types/reports'

// These tests use a STUBBED API: they prove the screens, not the backend (the backend tests prove the numbers).
const BASE = `/api/v1/organizations/${ORG_ID}/reports`
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const BASIC = ['organization.read', 'branch.read']
const REPORT_PERMS = [
  'report.financial',
  'report.operations',
  'report.staff',
  'report.read_own',
  'report.export',
  'report.insights',
  'inventory.report',
  'review.read',
  'complaint.read',
]
const owner = membership('owner', null, [...OWNER_PERMISSIONS, ...BASIC, ...REPORT_PERMS, 'report.configure'])
const manager = membership('branch_manager', BRANCH_1, [...BASIC, ...REPORT_PERMS])
const accountant = membership('accountant', null, [...BASIC, 'report.financial', 'report.export', 'inventory.report'])
const staff = membership('staff', BRANCH_1, [...BASIC, 'report.read_own'])
const frontDesk = membership('front_desk', BRANCH_1, [...BASIC, 'invoice.read', 'complaint.read'])
const customer = membership('customer', null, [...BASIC, 'notification.read'])

const signedIn = () => makeAuthClient(SESSION)
const sent = (spy: ReturnType<typeof mockApi>, path: string, method = 'GET') =>
  spy.mock.calls.filter(
    ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
  )
const queryOf = (call: [unknown, RequestInit?] | undefined) => new URL(String(call?.[0])).searchParams

function report(over: Partial<ReportResult> = {}): ReportResult {
  return {
    report: 'financial.summary',
    title: 'Financial summary',
    basis: 'Billed = issued invoices; collected = payments minus refunds',
    period: { start: '2026-11-01', end: '2026-11-20', compare_start: null, compare_end: null },
    branches: [{ id: BRANCH_1, name: 'First Test Branch' }],
    excluded_branches: [],
    metrics: [
      {
        key: 'billed_ex_gst',
        label: 'Net billed ex-GST (headline revenue)',
        value: '3860.48',
        kind: 'money',
        basis: 'billed',
        estimate: false,
        note: null,
        change: '12.5',
      },
      {
        key: 'net_revenue_ex_gst',
        label: 'Net revenue ex-GST',
        value: '3824.76',
        kind: 'money',
        basis: 'estimate',
        estimate: true,
        note: null,
        change: null,
      },
      {
        key: 'operating_margin',
        label: 'Operating margin (management estimate)',
        value: '-2446.43',
        kind: 'money',
        basis: 'management estimate',
        estimate: true,
        note: 'Not audited profit.',
        change: null,
      },
      {
        key: 'appointments_total',
        label: 'Appointments',
        value: '1234',
        kind: 'count',
        basis: null,
        estimate: false,
        note: null,
        change: null,
      },
    ],
    tables: [
      {
        key: 'by_branch',
        title: 'By branch',
        columns: [
          { key: 'branch', label: 'Branch', kind: 'text' },
          { key: 'billed_ex_gst', label: 'Billed ex-GST', kind: 'money' },
          { key: 'collected', label: 'Collected', kind: 'money' },
        ],
        rows: [
          { branch: 'Alpha', billed_ex_gst: '100.00', collected: '90.00' },
          { branch: 'Beta', billed_ex_gst: '300.00', collected: '250.00' },
          { branch: 'Gamma', billed_ex_gst: '200.00', collected: '210.00' },
        ],
        note: null,
        chart: 'bar',
        x: 'branch',
        series: ['billed_ex_gst', 'collected'],
      },
    ],
    completeness: [
      { code: 'refund_gst_estimate', severity: 'info', message: 'GST on refunds is an estimate.' },
      { code: 'not_audited', severity: 'warning', message: 'Operating margin is NOT audited profit.' },
    ],
    definitions: [
      {
        key: 'billed_ex_gst',
        label: 'Net billed ex-GST (headline revenue)',
        formula: 'sum of invoice taxable_total',
        source: 'invoices',
        date_rule: 'issue date',
        branch_rule: 'invoice branch',
        limitations: 'A reporting figure.',
      },
    ],
    ...over,
  }
}

const backend = (memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) => ({
  '/api/v1/me': makeMe(memberships),
  [`/api/v1/organizations/${ORG_ID}/branches`]: branchPage([B1]),
  [`${BASE}/scope/financial-summary`]: { branches: [{ id: BRANCH_1, name: 'First Test Branch' }], excluded: [] },
  ...extra,
})

afterEach(() => vi.restoreAllMocks())

describe('report navigation follows permissions', () => {
  it('shows an owner the reports', async () => {
    mockApi(backend([owner]))
    renderApp({ path: '/owner', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'Reports' })).toBeInTheDocument()
  })

  it('shows an accountant the reports but a staff member only their own performance', async () => {
    mockApi(backend([accountant]))
    const first = renderApp({ path: '/accountant', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'Reports' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'My performance' })).not.toBeInTheDocument()
    first.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend([staff]))
    renderApp({ path: '/staff', client: signedIn() })
    const staffNav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(staffNav).getByRole('link', { name: 'My performance' })).toBeInTheDocument()
    expect(within(staffNav).queryByRole('link', { name: 'Reports' })).not.toBeInTheDocument()
  })

  it('gives the front desk and a customer no report entry at all', async () => {
    mockApi(backend([frontDesk]))
    const first = renderApp({ path: '/front-desk', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).queryByRole('link', { name: /report|performance|insights/i })).not.toBeInTheDocument()
    first.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend([customer]))
    renderApp({ path: '/customer', client: signedIn() })
    await screen.findAllByRole('link')
    expect(screen.queryByRole('link', { name: /^reports$/i })).not.toBeInTheDocument()
  })

  it('keeps staff and the front desk away from report pages even by URL', async () => {
    mockApi(backend([staff]))
    const first = renderApp({ path: '/reports/financial', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
    first.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend([frontDesk]))
    renderApp({ path: '/reports', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
  })
})

describe('the financial report screen', () => {
  const summary = `${BASE}/financial/summary`

  it('asks the server for the chosen period and shows figures, estimate flags and completeness notes', async () => {
    const spy = mockApi(backend([manager], { [summary]: report() }))
    renderApp({ path: '/reports/financial', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Financial summary' })).toBeInTheDocument()
    const card = screen.getByRole('group', { name: 'Net billed ex-GST (headline revenue)' })
    expect(within(card).getByText('₹3,860.48')).toBeInTheDocument()
    expect(within(card).getByText(/\+12\.5%/)).toBeInTheDocument() // change as text and an arrow, not colour alone
    // an estimate is labelled as one
    const estimate = screen.getByRole('group', { name: 'Net revenue ex-GST' })
    expect(within(estimate).getByText('Estimate')).toBeInTheDocument()
    // the margin keeps its exact name and a negative amount is shown as such
    const margin = screen.getByRole('group', { name: 'Operating margin (management estimate)' })
    expect(within(margin).getByText('-₹2,446.43')).toBeInTheDocument()
    expect(within(margin).getByText('Estimate')).toBeInTheDocument()
    expect(screen.getByText('1,234')).toBeInTheDocument()
    // completeness: a warning carries the word Warning as text
    expect(screen.getByText('Operating margin is NOT audited profit.')).toBeInTheDocument()
    expect(screen.getByText('GST on refunds is an estimate.')).toBeInTheDocument()
    expect(screen.getAllByText('Warning:').length).toBeGreaterThan(0)
    const q = queryOf(sent(spy, summary)[0] as [unknown, RequestInit?])
    expect(q.get('from')).toMatch(/^\d{4}-\d{2}-01$/) // this month, first day
    expect(q.get('to')).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(q.has('compare')).toBe(false)
  })

  it('shows how each figure is calculated', async () => {
    mockApi(backend([manager], { [summary]: report() }))
    const { user } = renderApp({ path: '/reports/financial', client: signedIn() })
    const card = await screen.findByRole('group', { name: 'Net billed ex-GST (headline revenue)' })
    await user.click(within(card).getByText('How this is calculated'))
    expect(within(card).getByText('sum of invoice taxable_total')).toBeInTheDocument()
    expect(within(card).getByText('A reporting figure.')).toBeInTheDocument()
  })

  it('draws an accessible chart together with the same numbers as a table, never relying on colour alone', async () => {
    mockApi(backend([manager], { [summary]: report() }))
    renderApp({ path: '/reports/financial', client: signedIn() })
    const chart = await screen.findByRole('img', { name: /^By branch/ })
    expect(chart.tagName.toLowerCase()).toBe('svg')
    expect(chart.querySelector('desc')?.textContent).toContain('Alpha: Billed ex-GST ₹100.00')
    expect(chart.querySelectorAll('pattern').length).toBeGreaterThanOrEqual(3) // a fill pattern per series
    expect(chart.querySelectorAll('animate, animateTransform').length).toBe(0) // static: nothing to reduce
    const legend = screen.getByRole('list', { name: 'Series' })
    expect(within(legend).getByText('Billed ex-GST')).toBeInTheDocument() // the series is named in text
    const table = screen.getByRole('table', { name: 'By branch' })
    expect(within(table).getByText('₹300.00')).toBeInTheDocument()
    expect(screen.getByText('The same numbers are in the table below the chart.')).toBeInTheDocument()
  })

  it('sorts a table from the keyboard-reachable column buttons', async () => {
    mockApi(backend([manager], { [summary]: report() }))
    const { user } = renderApp({ path: '/reports/financial', client: signedIn() })
    const table = await screen.findByRole('table', { name: 'By branch' })
    const column = within(table).getByRole('columnheader', { name: /Billed ex-GST/ })
    expect(column).toHaveAttribute('aria-sort', 'none')
    await user.click(within(column).getByRole('button', { name: 'Sort by Billed ex-GST' }))
    expect(column).toHaveAttribute('aria-sort', 'ascending')
    const first = () => within(table).getAllByRole('row')[1]
    expect(within(first()!).getByText('Alpha')).toBeInTheDocument()
    await user.click(within(column).getByRole('button', { name: 'Sort by Billed ex-GST' }))
    expect(column).toHaveAttribute('aria-sort', 'descending')
    expect(within(first()!).getByText('Beta')).toBeInTheDocument() // 300 first: numeric, not text, order
  })

  it('offers only the branches the server says the report can cover and narrows with the choice', async () => {
    const spy = mockApi(backend([manager], { [summary]: report() }))
    const { user } = renderApp({ path: '/reports/financial', client: signedIn() })
    const select = await screen.findByLabelText('Branch')
    await waitFor(() =>
      expect(
        within(select)
          .getAllByRole('option')
          .map((o) => o.textContent),
      ).toEqual(['All branches I can report on', 'First Test Branch']),
    )
    await user.selectOptions(select, BRANCH_1)
    await waitFor(() =>
      expect(queryOf(sent(spy, summary).at(-1) as [unknown, RequestInit?]).get('branch_id')).toBe(BRANCH_1),
    )
  })

  it('changes the period from a quick range, validates custom dates and can compare with the previous period', async () => {
    const spy = mockApi(backend([manager], { [summary]: report() }))
    const { user } = renderApp({ path: '/reports/financial', client: signedIn() })
    await screen.findByRole('heading', { name: 'Financial summary' })
    await user.selectOptions(screen.getByLabelText('Quick range'), 'last7')
    await waitFor(() => {
      const q = queryOf(sent(spy, summary).at(-1) as [unknown, RequestInit?])
      expect(new Date(q.get('to') ?? '').getTime() - new Date(q.get('from') ?? '').getTime()).toBe(6 * 86_400_000)
    })
    await user.click(screen.getByLabelText('Compare with the previous period'))
    await waitFor(() =>
      expect(queryOf(sent(spy, summary).at(-1) as [unknown, RequestInit?]).get('compare')).toBe('true'),
    )
    const before = sent(spy, summary).length
    const to = screen.getByLabelText('To')
    await user.clear(to)
    await user.type(to, '2020-01-01')
    expect(await screen.findByRole('alert')).toHaveTextContent('The end date is before the start date.')
    expect(sent(spy, summary).length).toBe(before) // an invalid period is never sent
  })

  it('shows loading, error and empty states honestly', async () => {
    mockApi(backend([manager], { [summary]: () => errorResponse(500, 'internal_error') }))
    const first = renderApp({ path: '/reports/financial', client: signedIn() })
    expect(await screen.findByText('This report could not be loaded.')).toBeInTheDocument()
    first.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend([manager], { [summary]: report({ metrics: [], tables: [], completeness: [] }) }))
    renderApp({ path: '/reports/financial', client: signedIn() })
    expect(await screen.findByText('There is nothing to show for this period.')).toBeInTheDocument()
  })

  it('flags branches that are left out and why', async () => {
    mockApi(
      backend([manager], {
        [summary]: report({ excluded_branches: [{ id: 'x', name: 'Far Branch', reason: 'time zone not set' }] }),
      }),
    )
    renderApp({ path: '/reports/financial', client: signedIn() })
    expect(await screen.findByText('Far Branch is not in this report: time zone not set.')).toBeInTheDocument()
  })

  it('always shows the number of branches excluded for a missing time zone, including zero', async () => {
    mockApi(backend([manager], { [summary]: report({ excluded_branches: [] }) }))
    const zero = renderApp({ path: '/reports/financial', client: signedIn() })
    const none = await screen.findByTestId('excluded-branch-count')
    expect(none).toHaveTextContent('Branches left out because they have no time zone: 0.')
    expect(none).toHaveTextContent('excluded from date-based figures')
    expect(none).not.toHaveTextContent('Warning')
    zero.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(
      backend([manager], {
        [summary]: report({
          excluded_branches: [
            { id: 'x', name: 'Far Branch', reason: 'time zone not set' },
            { id: 'y', name: 'Other Branch', reason: 'time zone not set' },
          ],
        }),
      }),
    )
    renderApp({ path: '/reports/financial', client: signedIn() })
    const two = await screen.findByTestId('excluded-branch-count')
    expect(two).toHaveTextContent('Branches left out because they have no time zone: 2.')
    expect(two).toHaveTextContent('Warning')
  })

  it('switches between the reports of a family without reloading the page', async () => {
    const spy = mockApi(
      backend([manager], {
        [summary]: report(),
        [`${BASE}/financial/profitability`]: report({ title: 'Operating margin (management estimate)' }),
      }),
    )
    const { user } = renderApp({ path: '/reports/financial', client: signedIn() })
    await screen.findByRole('heading', { name: 'Financial summary' })
    await user.click(screen.getByRole('button', { name: 'Operating margin' }))
    expect(await screen.findByRole('heading', { name: 'Operating margin (management estimate)' })).toBeInTheDocument()
    expect(sent(spy, `${BASE}/financial/profitability`).length).toBeGreaterThan(0)
  })
})

describe('exports', () => {
  const summary = `${BASE}/financial/summary`

  it('offers CSV and PDF to people with the export permission and downloads exactly the requested report', async () => {
    URL.createObjectURL = vi.fn(() => 'blob:test')
    URL.revokeObjectURL = vi.fn()
    const spy = mockApi(backend([manager], { [summary]: report(), [`${BASE}/financial-summary/export.csv`]: 'a,b' }))
    const { user } = renderApp({ path: '/reports/financial', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Download CSV' }))
    await waitFor(() => expect(sent(spy, `${BASE}/financial-summary/export.csv`).length).toBe(1))
    const q = queryOf(sent(spy, `${BASE}/financial-summary/export.csv`)[0] as [unknown, RequestInit?])
    expect(q.get('from')).toBe(queryOf(sent(spy, summary)[0] as [unknown, RequestInit?]).get('from')) // same period as the screen
    expect(screen.getByText('The export contains exactly what is shown on this screen.')).toBeInTheDocument()
  })

  it('shows no export buttons to someone without report.export', async () => {
    const noExport = membership('branch_manager', BRANCH_1, [...BASIC, 'report.financial'])
    mockApi(backend([noExport], { [summary]: report() }))
    renderApp({ path: '/reports/financial', client: signedIn() })
    await screen.findByRole('heading', { name: 'Financial summary' })
    expect(screen.queryByRole('button', { name: /download/i })).not.toBeInTheDocument()
  })
})

describe('my performance', () => {
  const mine = `${BASE}/me/performance`

  it('shows the staff member their own activity', async () => {
    mockApi(
      backend([staff], {
        [mine]: report({
          report: 'me.performance',
          title: 'My performance',
          metrics: [
            {
              key: 'my_services',
              label: 'My services',
              value: '12',
              kind: 'count',
              basis: null,
              estimate: false,
              note: null,
              change: null,
            },
          ],
          tables: [],
          completeness: [
            { code: 'own_data_only', severity: 'info', message: 'This page shows only your own activity.' },
          ],
        }),
      }),
    )
    renderApp({ path: '/reports/me', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'My performance', level: 2 })).toBeInTheDocument()
    expect(screen.getByText('12')).toBeInTheDocument()
    expect(screen.queryByText(/revenue/i, { selector: 'dt, th, [role=group]' })).not.toBeInTheDocument()
  })

  it('explains when there is no staff record instead of showing an error', async () => {
    mockApi(backend([staff], { [mine]: () => errorResponse(404, 'not_found') }))
    renderApp({ path: '/reports/me', client: signedIn() })
    expect(
      await screen.findByText('There is no staff record linked to your account, so there is nothing to show here.'),
    ).toBeInTheDocument()
  })
})

describe('insights', () => {
  const insightsPath = `${BASE}/insights`
  const result = (over: Partial<InsightsResult> = {}): InsightsResult => ({
    period: { start: '2026-11-01', end: '2026-11-20', compare_start: null, compare_end: null },
    branches: [{ id: BRANCH_1, name: 'First Test Branch' }],
    rules: [
      { rule_key: 'revenue_decline', label: 'Revenue decline', enabled: false, change_percent: null, min_sample: null },
      {
        rule_key: 'rating_decline',
        label: 'Average rating decline',
        enabled: false,
        change_percent: null,
        min_sample: null,
      },
    ],
    insights: [],
    notes: [
      'An insight is a pattern in the numbers, not a conclusion. It does not trigger any action or notification.',
    ],
    ...over,
  })
  const extra = (r: InsightsResult) => ({
    [insightsPath]: r,
    [`${BASE}/scope/insights`]: { branches: [{ id: BRANCH_1, name: 'First Test Branch' }], excluded: [] },
  })

  it('says every rule is off until the Owner sets thresholds, and offers the settings only to the Owner', async () => {
    mockApi(backend([manager], extra(result())))
    const first = renderApp({ path: '/reports/insights', client: signedIn() })
    expect(await screen.findByText(/No insight rule is switched on yet/)).toBeInTheDocument()
    expect(screen.queryByText('Insight rules')).not.toBeInTheDocument()
    first.router.dispose()
    cleanup()
    vi.restoreAllMocks()
    mockApi(backend([owner], extra(result())))
    renderApp({ path: '/reports/insights', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Insight rules' })).toBeInTheDocument()
  })

  it('shows an insight with its evidence and no recommendation', async () => {
    mockApi(
      backend(
        [manager],
        extra(
          result({
            rules: [
              {
                rule_key: 'revenue_decline',
                label: 'Revenue decline',
                enabled: true,
                change_percent: '20.00',
                min_sample: 5,
              },
            ],
            insights: [
              {
                rule_key: 'revenue_decline',
                title: 'Billed revenue is lower than in the previous period',
                message: 'Net billed ex-GST was 803.61 (9 invoices) against 2857.16 (6 invoices).',
                evidence: {
                  metric: 'Net billed ex-GST',
                  current: '803.61',
                  previous: '2857.16',
                  change_percent: '-71.9',
                  current_sample: 9,
                  previous_sample: 6,
                  threshold_percent: '20.00',
                  min_sample: 5,
                },
                report: 'financial-summary',
                branch_id: null,
              },
            ],
          }),
        ),
      ),
    )
    renderApp({ path: '/reports/insights', client: signedIn() })
    expect(
      await screen.findByRole('heading', { name: 'Billed revenue is lower than in the previous period' }),
    ).toBeInTheDocument()
    const evidence = screen.getByLabelText('Evidence')
    expect(within(evidence).getByText('803.61')).toBeInTheDocument()
    expect(within(evidence).getByText('-71.9%')).toBeInTheDocument()
    expect(within(evidence).getByText('9 / 6')).toBeInTheDocument()
    expect(screen.queryByText(/recommend|dismiss|discipline|fire/i)).not.toBeInTheDocument()
  })

  it('lets the Owner save a rule only with both thresholds', async () => {
    const put = vi.fn(
      () =>
        new Response(
          JSON.stringify({
            rule_key: 'revenue_decline',
            label: 'Revenue decline',
            enabled: true,
            change_percent: '25',
            min_sample: 10,
          }),
        ),
    )
    const spy = mockApi(backend([owner], { ...extra(result()), [`${BASE}/insights/settings/revenue_decline`]: put }))
    const { user } = renderApp({ path: '/reports/insights', client: signedIn() })
    const row = (await screen.findByText('Revenue decline', { selector: 'div' })).closest('li')!
    await user.click(within(row).getByLabelText('On'))
    expect(within(row).getByText('Set both thresholds to switch a rule on.')).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Save rule' })).toBeDisabled()
    await user.type(within(row).getByLabelText('Change threshold (%)'), '25')
    await user.type(within(row).getByLabelText('Minimum records in each period'), '10')
    await user.click(within(row).getByRole('button', { name: 'Save rule' }))
    await waitFor(() => expect(sent(spy, `${BASE}/insights/settings/revenue_decline`, 'PUT').length).toBe(1))
    // the list reloads after saving, and the confirmation must survive that reload
    expect(await within(row).findByText('Saved.')).toBeInTheDocument()
    await waitFor(() => expect(sent(spy, insightsPath).length).toBeGreaterThan(1))
    expect(within(row).getByText('Saved.')).toBeInTheDocument()
    expect(JSON.parse(String(sent(spy, `${BASE}/insights/settings/revenue_decline`, 'PUT')[0]![1]?.body))).toEqual({
      enabled: true,
      change_percent: '25',
      min_sample: 10,
    })
  })
})

describe('the overview', () => {
  it('lists only the report families the person may open, with headline figures from the server', async () => {
    mockApi(
      backend([accountant], {
        [`${BASE}/financial/summary`]: report(),
        [`${BASE}/inventory/summary`]: report({
          report: 'inventory.summary',
          title: 'Inventory',
          metrics: [
            {
              key: 'stock_value',
              label: 'Stock value (partial)',
              value: '2092.50',
              kind: 'money',
              basis: null,
              estimate: false,
              note: null,
              change: null,
            },
          ],
          tables: [],
          completeness: [],
        }),
      }),
    )
    renderApp({ path: '/reports', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Financial reports' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Inventory reports' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Staff performance' })).not.toBeInTheDocument()
    expect(await screen.findByText('₹2,092.50')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open: Financial reports' })).toHaveAttribute('href', '/reports/financial')
  })
})

describe('formatting and periods', () => {
  it('formats values by kind without rounding money through floating point', () => {
    expect(formatValue('3860.48', 'money', 'en')).toBe('₹3,860.48')
    expect(formatValue('-2446.43', 'money', 'en')).toBe('-₹2,446.43')
    expect(formatValue('1234', 'count', 'en')).toBe('1,234')
    expect(formatValue('42.9', 'percent', 'en')).toBe('42.9%')
    expect(formatValue(null, 'money', 'en')).toBe('—')
    expect(formatValue('x', 'text', 'en')).toBe('x')
    expect(geometry('12.5')).toBe(12.5)
    expect(geometry(null)).toBe(0)
  })

  it('writes a change as text with an arrow', () => {
    expect(formatChange('12.5')).toEqual({ text: '+12.5%', arrow: '↑' })
    expect(formatChange('-40.0')).toEqual({ text: '-40.0%', arrow: '↓' })
    expect(formatChange('0')).toEqual({ text: '0%', arrow: '→' })
    expect(formatChange(null)).toBeNull()
  })

  it('computes the quick ranges from the local date and validates custom ranges like the server', () => {
    const now = new Date(2026, 10, 20) // 20 Nov 2026
    expect(presetRange('today', now)).toEqual({ from: '2026-11-20', to: '2026-11-20' })
    expect(presetRange('last7', now)).toEqual({ from: '2026-11-14', to: '2026-11-20' })
    expect(presetRange('thisMonth', now)).toEqual({ from: '2026-11-01', to: '2026-11-20' })
    expect(presetRange('lastMonth', now)).toEqual({ from: '2026-10-01', to: '2026-10-31' })
    expect(presetRange('thisQuarter', now)).toEqual({ from: '2026-10-01', to: '2026-11-20' })
    expect(presetRange('thisYear', now)).toEqual({ from: '2026-01-01', to: '2026-11-20' })
    expect(isoDate(new Date(2026, 0, 5))).toBe('2026-01-05')
    expect(periodProblem('2026-02-01', '2026-01-01')).toBe('order')
    expect(periodProblem('2024-01-01', '2026-11-01')).toBe('long')
    expect(periodProblem('2026-01-01', '2026-01-01')).toBeNull()
  })

  it('maps a report key to its API path', () => {
    expect(reportPath('financial-summary')).toBe('financial/summary')
    expect(reportPath('financial-revenue-by-service')).toBe('financial/revenue-by-service')
  })
})

describe('the other chart types', () => {
  const table = (chart: 'line' | 'stacked'): ReportTable => ({
    key: 't',
    title: 'Monthly rating',
    columns: [
      { key: 'month', label: 'Month', kind: 'text' },
      { key: 'a', label: 'Reviews', kind: 'count' },
      { key: 'b', label: 'Complaints', kind: 'count' },
    ],
    rows: [
      { month: '2026-09', a: '5', b: '1' },
      { month: '2026-10', a: '7', b: '2' },
      { month: '2026-11', a: '3', b: '0' },
    ],
    note: null,
    chart,
    x: 'month',
    series: ['a', 'b'],
  })

  it('draws a line chart with a different marker and dash per series and the numbers in its description', () => {
    render(<LineChart table={table('line')} language="en" />)
    const svg = screen.getByRole('img', { name: /Monthly rating/ })
    expect(svg.querySelector('desc')?.textContent).toContain('2026-10: Reviews 7, Complaints 2')
    const lines = svg.querySelectorAll('polyline')
    expect(lines).toHaveLength(2)
    expect(lines[0]?.getAttribute('stroke-dasharray') ?? '').not.toBe(lines[1]?.getAttribute('stroke-dasharray'))
    expect(svg.querySelectorAll('circle').length).toBeGreaterThan(0) // series one: circles
    expect(svg.querySelectorAll('rect').length).toBeGreaterThan(0) // series two: squares
    expect(screen.getByRole('list', { name: 'Series' })).toHaveTextContent('Complaints')
  })

  it('draws a stacked bar with a pattern per series and draws nothing for an empty table', () => {
    const { container } = render(<StackedBar table={table('stacked')} language="en" />)
    const svg = screen.getByRole('img', { name: /Monthly rating/ })
    expect(svg.querySelectorAll('pattern').length).toBeGreaterThanOrEqual(2)
    expect(container.querySelectorAll('animate').length).toBe(0)
    cleanup()
    const empty = render(<StackedBar table={{ ...table('stacked'), rows: [] }} language="en" />)
    expect(empty.container.querySelector('svg')).toBeNull()
  })

  it('gives a sparkline a text equivalent', () => {
    render(<Sparkline values={[3, 5, 4, 8]} label="Services" />)
    expect(screen.getByRole('img', { name: 'Services: 3, 5, 4, 8' })).toBeInTheDocument()
    cleanup()
    const none = render(<Sparkline values={[1]} label="Too short" />)
    expect(none.container.querySelector('svg')).toBeNull()
  })
})
