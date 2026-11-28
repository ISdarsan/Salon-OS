import type {
  AccessUserPage,
  AccessUser,
  AddonOption,
  ChangeResult,
  CustomerLookupMatch,
  CustomerLookupResult,
  HistoryItem,
  LegacyReport,
  ManagerReportRollout,
  ProfileLookupResult,
  RoleOption,
} from '@/types/access'
import { apiGet, apiPost } from './apiClient'

const base = (org: string) => `/api/v1/organizations/${org}`
type Params = Record<string, string | number | undefined>
const opts = (params?: Params, signal?: AbortSignal) => ({
  ...(params ? { params } : {}),
  ...(signal ? { signal } : {}),
})

/** User and access management. The server decides every request; this only calls it. */
export const accessApi = {
  roles: (org: string, signal?: AbortSignal) =>
    apiGet<RoleOption[]>(`${base(org)}/access/roles`, opts(undefined, signal)),
  users: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<AccessUserPage>(`${base(org)}/access/users`, opts(params, signal)),
  user: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<AccessUser>(`${base(org)}/access/users/${id}`, opts(undefined, signal)),
  lookup: (org: string, email: string) => apiPost<ProfileLookupResult>(`${base(org)}/access/lookup`, { email }),
  assign: (org: string, body: { user_id: string; role_key: string; branch_ids: string[] }) =>
    apiPost<ChangeResult>(`${base(org)}/access/memberships`, body),
  changeUser: (org: string, id: string, action: 'suspend' | 'reactivate' | 'revoke') =>
    apiPost<ChangeResult>(`${base(org)}/access/users/${id}/${action}`),
  changeMembership: (org: string, id: string, action: 'suspend' | 'reactivate' | 'revoke') =>
    apiPost<ChangeResult>(`${base(org)}/access/memberships/${id}/${action}`),
  grantDelegation: (org: string, body: { user_id: string; branch_id: string }) =>
    apiPost<ChangeResult>(`${base(org)}/access/delegations`, body),
  revokeDelegation: (org: string, body: { user_id: string; branch_id: string }) =>
    apiPost<ChangeResult>(`${base(org)}/access/delegations/revoke`, body),
  history: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<HistoryItem[]>(`${base(org)}/access/users/${id}/history`, opts(undefined, signal)),
  legacy: (org: string, signal?: AbortSignal) =>
    apiGet<LegacyReport>(`${base(org)}/access/legacy`, opts(undefined, signal)),
  applyLegacy: (
    org: string,
    mappings: { membership_id: string; branch_ids: string[]; confirm: boolean; accept_added_permissions: boolean }[],
  ) => apiPost<LegacyReport>(`${base(org)}/access/legacy/apply`, { mappings }),
  addons: (org: string, signal?: AbortSignal) =>
    apiGet<AddonOption[]>(`${base(org)}/access/addons`, opts(undefined, signal)),
  grantAddon: (org: string, body: { user_id: string; branch_id: string; addon_key: string }) =>
    apiPost<ChangeResult>(`${base(org)}/access/addons`, body),
  revokeAddon: (org: string, body: { user_id: string; branch_id: string; addon_key: string }) =>
    apiPost<ChangeResult>(`${base(org)}/access/addons/revoke`, body),
  managerReports: (org: string, signal?: AbortSignal) =>
    apiGet<ManagerReportRollout>(`${base(org)}/access/addons/manager-reports`, opts(undefined, signal)),
  customerLookup: (org: string, body: { phone?: string; email?: string }) =>
    apiPost<CustomerLookupResult>(`${base(org)}/customers/lookup`, body),
  customerAssociate: (org: string, id: string, body: { branch_id: string; phone?: string; email?: string }) =>
    apiPost<CustomerLookupMatch>(`${base(org)}/customers/${id}/associate`, body),
}
