import type { InsightRule, InsightsResult, ReportKey, ReportPeriod, ReportResult, ReportScope } from '@/types/reports'
import { apiGet, apiPut, apiRequest } from './apiClient'
import { saveBlob } from './financeService'

const base = (org: string) => `/api/v1/organizations/${org}/reports`

/** `financial-summary` -> `financial/summary` (the first hyphen separates the family from the report). */
export const reportPath = (key: ReportKey | string) => key.replace('-', '/')

function params(period: ReportPeriod, branchId?: string) {
  return {
    from: period.from,
    to: period.to,
    ...(period.compare ? { compare: 'true' } : {}),
    ...(branchId ? { branch_id: branchId } : {}),
  }
}

/** Reports. Permissions and branch scope are decided by the server; these calls only name a report and a period. */
export const reportsApi = {
  report: (org: string, key: ReportKey, period: ReportPeriod, branchId?: string, signal?: AbortSignal) =>
    apiGet<ReportResult>(`${base(org)}/${reportPath(key)}`, {
      params: params(period, branchId),
      ...(signal ? { signal } : {}),
    }),
  scope: (org: string, key: string, signal?: AbortSignal) =>
    apiGet<ReportScope>(`${base(org)}/scope/${key}`, signal ? { signal } : {}),
  mine: (org: string, period: ReportPeriod, signal?: AbortSignal) =>
    apiGet<ReportResult>(`${base(org)}/me/performance`, {
      params: params(period),
      ...(signal ? { signal } : {}),
    }),
  insights: (org: string, period: ReportPeriod, branchId?: string, signal?: AbortSignal) =>
    apiGet<InsightsResult>(`${base(org)}/insights`, {
      params: params(period, branchId),
      ...(signal ? { signal } : {}),
    }),
  insightSettings: (org: string, signal?: AbortSignal) =>
    apiGet<InsightRule[]>(`${base(org)}/insights/settings`, signal ? { signal } : {}),
  saveInsightRule: (
    org: string,
    rule: string,
    body: { enabled: boolean; change_percent: string | null; min_sample: number | null },
  ) => apiPut<InsightRule>(`${base(org)}/insights/settings/${rule}`, body),
  exportFile: (org: string, key: ReportKey, kind: 'csv' | 'pdf', period: ReportPeriod, branchId?: string) =>
    apiRequest<Blob>('GET', `${base(org)}/${key}/export.${kind}`, {
      params: params(period, branchId),
      asBlob: true,
    }),
}

/** Download an export under a predictable file name. */
export async function downloadReport(
  org: string,
  key: ReportKey,
  kind: 'csv' | 'pdf',
  period: ReportPeriod,
  branchId?: string,
): Promise<void> {
  saveBlob(await reportsApi.exportFile(org, key, kind, period, branchId), `${key}.${kind}`)
}
