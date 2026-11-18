import type { Page } from '@/types/api'
import type {
  BranchRef,
  Batch,
  Consumption,
  ConsumptionEntryInput,
  ConsumptionPreview,
  Dashboard,
  ImportBatch,
  ImportInspect,
  ImportMapping,
  ImportPreview,
  InventorySettings,
  Level,
  Movement,
  MovementReportRow,
  PendingItem,
  Profile,
  ProductStock,
  PurchaseOrder,
  Receipt,
  RetailProduct,
  StockEntryInput,
  Supplier,
  Transfer,
} from '@/types/inventory'
import { apiGet, apiPatch, apiPost, apiPut } from './apiClient'
import { newIdempotencyKey } from './billingService'

export { newIdempotencyKey }

const base = (org: string) => `/api/v1/organizations/${org}`
type Params = Record<string, string | number | string[] | undefined>
const opts = (params?: Params, signal?: AbortSignal) => ({
  ...(params ? { params } : {}),
  ...(signal ? { signal } : {}),
})
const keyed = (key: string) => ({ headers: { 'Idempotency-Key': key } })

export const inventoryApi = {
  settings: (org: string, signal?: AbortSignal) =>
    apiGet<InventorySettings>(`${base(org)}/inventory/settings`, opts(undefined, signal)),
  saveSettings: (org: string, body: Record<string, unknown>) =>
    apiPut<InventorySettings>(`${base(org)}/inventory/settings`, body),
  branches: (org: string, signal?: AbortSignal) =>
    apiGet<BranchRef[]>(`${base(org)}/inventory/branches`, opts(undefined, signal)),
  overview: (org: string, branch: string | null, signal?: AbortSignal) =>
    apiGet<Dashboard>(`${base(org)}/inventory/overview`, opts(branch ? { branch_id: branch } : undefined, signal)),
  products: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Level>>(`${base(org)}/inventory/products`, opts(params, signal)),
  product: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<ProductStock>(`${base(org)}/inventory/products/${id}`, opts(undefined, signal)),
  saveProfile: (org: string, id: string, body: Record<string, unknown>) =>
    apiPut<Profile>(`${base(org)}/inventory/products/${id}/profile`, body),
  saveBranchSetting: (org: string, branch: string, id: string, body: Record<string, unknown>) =>
    apiPut(`${base(org)}/branches/${branch}/inventory/products/${id}/settings`, body),
  movements: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Movement>>(`${base(org)}/stock/movements`, opts(params, signal)),
  entry: (org: string, branch: string, body: StockEntryInput, key: string) =>
    apiPost<Movement[]>(`${base(org)}/branches/${branch}/stock/entries`, body, keyed(key)),
  reverse: (org: string, id: string, reason: string, key: string) =>
    apiPost<Movement>(`${base(org)}/stock/movements/${id}/reverse`, { reason }, keyed(key)),
  batches: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Batch[]>(`${base(org)}/stock/batches`, opts(params, signal)),
  suppliers: (org: string, signal?: AbortSignal) =>
    apiGet<Page<Supplier>>(`${base(org)}/suppliers`, opts({ limit: 200 }, signal)),
  createSupplier: (org: string, body: Record<string, unknown>) => apiPost<Supplier>(`${base(org)}/suppliers`, body),
  updateSupplier: (org: string, id: string, body: Record<string, unknown>) =>
    apiPatch<Supplier>(`${base(org)}/suppliers/${id}`, body),
  purchaseOrders: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<PurchaseOrder>>(`${base(org)}/purchase-orders`, opts(params, signal)),
  createPo: (org: string, branch: string, body: Record<string, unknown>, key: string) =>
    apiPost<PurchaseOrder>(`${base(org)}/branches/${branch}/purchase-orders`, body, keyed(key)),
  placePo: (org: string, id: string) => apiPost<PurchaseOrder>(`${base(org)}/purchase-orders/${id}/place`),
  cancelPo: (org: string, id: string, reason: string) =>
    apiPost<PurchaseOrder>(`${base(org)}/purchase-orders/${id}/cancel`, { reason }),
  receipts: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Receipt>>(`${base(org)}/goods-receipts`, opts(params, signal)),
  createReceipt: (org: string, branch: string, body: Record<string, unknown>, key: string) =>
    apiPost<Receipt>(`${base(org)}/branches/${branch}/goods-receipts`, body, keyed(key)),
  transfers: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Transfer>>(`${base(org)}/transfers`, opts(params, signal)),
  createTransfer: (org: string, branch: string, body: Record<string, unknown>, key: string) =>
    apiPost<Transfer>(`${base(org)}/branches/${branch}/transfers`, body, keyed(key)),
  dispatchTransfer: (org: string, id: string) => apiPost<Transfer>(`${base(org)}/transfers/${id}/dispatch`),
  receiveTransfer: (org: string, id: string, lines: { line_id: string; received_quantity: string }[], note?: string) =>
    apiPost<Transfer>(`${base(org)}/transfers/${id}/receive`, { lines, ...(note ? { note } : {}) }),
  cancelTransfer: (org: string, id: string, reason: string) =>
    apiPost<Transfer>(`${base(org)}/transfers/${id}/cancel`, { reason }),
  pending: (org: string, branch: string, signal?: AbortSignal) =>
    apiGet<{ trigger: string; items: PendingItem[] }>(
      `${base(org)}/branches/${branch}/consumption/pending`,
      opts(undefined, signal),
    ),
  preview: (org: string, target: { appointment_service_id?: string; invoice_line_id?: string }, signal?: AbortSignal) =>
    apiGet<ConsumptionPreview>(`${base(org)}/consumption/preview`, opts(target, signal)),
  confirm: (
    org: string,
    body: {
      appointment_service_id?: string
      invoice_line_id?: string
      entries: ConsumptionEntryInput[]
      note?: string
    },
    key: string,
  ) => apiPost<Consumption>(`${base(org)}/consumption`, body, keyed(key)),
  consumptions: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Consumption>>(`${base(org)}/consumption`, opts(params, signal)),
  reverseConsumption: (org: string, id: string, reason: string) =>
    apiPost<Consumption>(`${base(org)}/consumption/${id}/reverse`, { reason }),
  retailProducts: (org: string, branch: string, signal?: AbortSignal) =>
    apiGet<RetailProduct[]>(`${base(org)}/branches/${branch}/retail-products`, opts(undefined, signal)),
  inspectFile: (org: string, branch: string, file: File) =>
    apiPost<ImportInspect>(`${base(org)}/branches/${branch}/inventory/imports/inspect`, undefined, {
      params: { filename: file.name },
      rawBody: file,
    }),
  previewFile: (org: string, branch: string, file: File, mapping: ImportMapping) =>
    apiPost<ImportPreview>(`${base(org)}/branches/${branch}/inventory/imports/preview`, undefined, {
      params: { filename: file.name, mapping: JSON.stringify(mapping) },
      rawBody: file,
    }),
  imports: (org: string, branch: string | null, signal?: AbortSignal) =>
    apiGet<Page<ImportBatch>>(
      `${base(org)}/inventory/imports`,
      opts(branch ? { branch_id: branch } : undefined, signal),
    ),
  approveImport: (org: string, id: string, body: { as_of_date: string; note: string }) =>
    apiPost<ImportBatch>(`${base(org)}/inventory/imports/${id}/approve`, body),
  rejectImport: (org: string, id: string) => apiPost<ImportBatch>(`${base(org)}/inventory/imports/${id}/reject`),
  movementReport: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<{ rows: MovementReportRow[] }>(`${base(org)}/inventory/reports/movements`, opts(params, signal)),
}
