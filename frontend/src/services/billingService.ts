import type { Page } from '@/types/api'
import type {
  BillingSettings,
  CollectionSummary,
  Invoice,
  InvoiceInput,
  InvoicePreview,
  InvoiceSummary,
  MembershipCard,
  MembershipStatus,
  Method,
  PaymentInput,
  PosCatalogue,
  Reconciliation,
  TaxSettings,
} from '@/types/billing'
import { apiGet, apiPost, apiPut } from './apiClient'

const base = (org: string) => `/api/v1/organizations/${org}`
type Params = Record<string, string | number | string[] | undefined>
const opts = (params?: Params, signal?: AbortSignal) => ({
  ...(params ? { params } : {}),
  ...(signal ? { signal } : {}),
})

/**
 * One key per user intent: a retry of the same click reuses the key, so a double submit or a flaky network can
 * never charge twice. Create a new key only when the person starts a new bill, payment or refund.
 */
export function newIdempotencyKey(): string {
  return globalThis.crypto.randomUUID().replaceAll('-', '')
}
const keyed = (key: string) => ({ headers: { 'Idempotency-Key': key } })

export const billingApi = {
  reviewInvite: (org: string, appointmentId: string) =>
    apiPost<{ token: string; expires_at: string }>(`${base(org)}/appointments/${appointmentId}/review-invite`, {}),
  catalogue: (org: string, branch: string, customerId: string | null, signal?: AbortSignal) =>
    apiGet<PosCatalogue>(
      `${base(org)}/branches/${branch}/billing/catalogue`,
      opts(customerId ? { customer_id: customerId } : undefined, signal),
    ),
  preview: (org: string, branch: string, body: InvoiceInput, signal?: AbortSignal) =>
    apiPost<InvoicePreview>(`${base(org)}/branches/${branch}/invoices/preview`, body, opts(undefined, signal)),
  issue: (org: string, branch: string, body: InvoiceInput, key: string) =>
    apiPost<Invoice>(`${base(org)}/branches/${branch}/invoices`, body, keyed(key)),
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<InvoiceSummary>>(`${base(org)}/invoices`, opts(params, signal)),
  get: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<Invoice>(`${base(org)}/invoices/${id}`, signal ? { signal } : undefined),
  pdf: (org: string, id: string) => apiGet<Blob>(`${base(org)}/invoices/${id}/pdf`, { asBlob: true }),
  addPayments: (org: string, id: string, payments: PaymentInput[], key: string) =>
    apiPost<Invoice>(`${base(org)}/invoices/${id}/payments`, { payments }, keyed(key)),
  refund: (
    org: string,
    id: string,
    body: { method: Method; amount: string; reason: string; reference?: string },
    key: string,
  ) => apiPost<Invoice>(`${base(org)}/invoices/${id}/refunds`, body, keyed(key)),
  cancel: (org: string, id: string, reason: string) =>
    apiPost<Invoice>(`${base(org)}/invoices/${id}/cancel`, { reason }),
  membership: (org: string, customerId: string, signal?: AbortSignal) =>
    apiGet<MembershipStatus>(`${base(org)}/customers/${customerId}/membership`, signal ? { signal } : undefined),
  issueMembership: (org: string, branch: string, customerId: string, payments: PaymentInput[], key: string) =>
    apiPost<MembershipCard>(
      `${base(org)}/branches/${branch}/memberships`,
      { customer_id: customerId, payments },
      keyed(key),
    ),
  revokeMembership: (org: string, cardId: string, reason: string) =>
    apiPost<MembershipCard>(`${base(org)}/memberships/${cardId}/revoke`, { reason }),
  summary: (org: string, branch: string, date: string | undefined, signal?: AbortSignal) =>
    apiGet<CollectionSummary>(
      `${base(org)}/branches/${branch}/billing/summary`,
      opts(date ? { date } : undefined, signal),
    ),
  reconcile: (org: string, branch: string, body: { business_date: string; counted_cash: string; note?: string }) =>
    apiPost<Reconciliation>(`${base(org)}/branches/${branch}/billing/reconciliations`, body),
  settings: (org: string, signal?: AbortSignal) =>
    apiGet<BillingSettings>(`${base(org)}/billing/settings`, signal ? { signal } : undefined),
  saveSettings: (org: string, body: Record<string, unknown>) =>
    apiPut<BillingSettings>(`${base(org)}/billing/settings`, body),
  tax: (org: string, branch: string, signal?: AbortSignal) =>
    apiGet<TaxSettings>(`${base(org)}/branches/${branch}/billing/tax-settings`, signal ? { signal } : undefined),
  saveTax: (org: string, branch: string, body: Record<string, unknown>) =>
    apiPut<TaxSettings>(`${base(org)}/branches/${branch}/billing/tax-settings`, body),
}
