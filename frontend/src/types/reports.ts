/** Phase 10 reports. Mirrors backend/app/schemas/reports.py. Money and percentages arrive as decimal strings. */

export type ReportKind = 'text' | 'money' | 'count' | 'percent' | 'number' | 'date' | 'days'

export interface ReportMetric {
  key: string
  label: string
  value: string | null
  kind: ReportKind
  basis: string | null
  estimate: boolean
  note: string | null
  change: string | null
}

export interface ReportColumn {
  key: string
  label: string
  kind: ReportKind
}

export interface ReportTable {
  key: string
  title: string
  columns: ReportColumn[]
  rows: Record<string, string | null>[]
  note: string | null
  chart: 'bar' | 'line' | 'stacked' | null
  x: string | null
  series: string[]
}

export interface Completeness {
  code: string
  severity: 'info' | 'warning'
  message: string
}

export interface BranchRef {
  id: string
  name: string
}

export interface ExcludedBranch extends BranchRef {
  reason: string
}

export interface PeriodInfo {
  start: string
  end: string
  compare_start: string | null
  compare_end: string | null
}

export interface MetricDefinition {
  key: string
  label: string
  formula: string
  source: string
  date_rule: string
  branch_rule: string
  limitations: string
}

export interface ReportResult {
  report: string
  title: string
  basis: string
  period: PeriodInfo
  branches: BranchRef[]
  excluded_branches: ExcludedBranch[]
  metrics: ReportMetric[]
  tables: ReportTable[]
  completeness: Completeness[]
  definitions: MetricDefinition[]
}

export interface ReportScope {
  branches: BranchRef[]
  excluded: ExcludedBranch[]
}

export interface InsightEvidence {
  metric: string
  current: string
  previous: string
  change_percent: string
  current_sample: number
  previous_sample: number
  threshold_percent: string
  min_sample: number
}

export interface Insight {
  rule_key: string
  title: string
  message: string
  evidence: InsightEvidence
  report: string
  branch_id: string | null
}

export interface InsightRule {
  rule_key: string
  label: string
  enabled: boolean
  change_percent: string | null
  min_sample: number | null
}

export interface InsightsResult {
  period: PeriodInfo
  branches: BranchRef[]
  rules: InsightRule[]
  insights: Insight[]
  notes: string[]
}

export interface ReportPeriod {
  from: string
  to: string
  compare: boolean
}

/** URL keys of the reports (the first hyphen separates the family from the report). */
export type ReportKey =
  | 'financial-summary'
  | 'financial-payments'
  | 'financial-receivables'
  | 'financial-revenue-by-service'
  | 'financial-tax'
  | 'financial-cancellations'
  | 'financial-profitability'
  | 'financial-materials-margin'
  | 'appointments-summary'
  | 'appointments-peak-times'
  | 'appointments-exceptions'
  | 'customers-summary'
  | 'customers-retention'
  | 'customers-membership'
  | 'inventory-summary'
  | 'inventory-consumption'
  | 'inventory-wastage'
  | 'inventory-reorder'
  | 'staff-performance'
  | 'staff-trends'
  | 'experience-summary'
  | 'experience-complaints'
  | 'experience-trends'
