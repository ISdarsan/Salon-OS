import type {
  EffectiveMapping,
  MappingCreateBody,
  MappingLine,
  Page,
  Product,
  ProductGroup,
  Service,
  ServiceCategory,
  ServiceCreateBody,
  ServiceVariant,
  StaffDesignation,
  StaffMember,
  VariantInput,
} from '@/types/api'
import { apiGet, apiPatch, apiPost, apiPut } from './apiClient'

/** Every call is scoped to one organization; the backend re-checks permission and tenant on each request. */
const base = (organizationId: string) => `/api/v1/organizations/${organizationId}`

type Params = Record<string, string | number | undefined>

// --------------------------------------------------------------------------- catalogue
export const catalogueApi = {
  categories: (org: string, signal?: AbortSignal) =>
    apiGet<ServiceCategory[]>(`${base(org)}/service-categories`, signal ? { signal } : undefined),
  createCategory: (org: string, name: string) => apiPost<ServiceCategory>(`${base(org)}/service-categories`, { name }),
  services: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Service>>(`${base(org)}/services`, { params, ...(signal ? { signal } : {}) }),
  createService: (org: string, body: ServiceCreateBody) => apiPost<Service>(`${base(org)}/services`, body),
  updateService: (org: string, id: string, body: Partial<Omit<ServiceCreateBody, 'variants'>>) =>
    apiPatch<Service>(`${base(org)}/services/${id}`, body),
  addVariant: (org: string, id: string, body: VariantInput) =>
    apiPost<ServiceVariant>(`${base(org)}/services/${id}/variants`, body),
  updateVariant: (org: string, id: string, variantId: string, body: Partial<VariantInput> & { status?: string }) =>
    apiPatch<ServiceVariant>(`${base(org)}/services/${id}/variants/${variantId}`, body),
}

// --------------------------------------------------------------------------- staff
export interface StaffBody {
  full_name: string
  display_name?: string | null
  designation_id?: string | null
  phone?: string | null
  email?: string | null
  status?: string
  branch_ids?: string[]
  primary_branch_id?: string | null
  service_ids?: string[]
}

export const staffApi = {
  designations: (org: string, signal?: AbortSignal) =>
    apiGet<StaffDesignation[]>(`${base(org)}/staff-designations`, signal ? { signal } : undefined),
  createDesignation: (org: string, name: string) =>
    apiPost<StaffDesignation>(`${base(org)}/staff-designations`, { name }),
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<StaffMember>>(`${base(org)}/staff`, { params, ...(signal ? { signal } : {}) }),
  create: (org: string, body: StaffBody) => apiPost<StaffMember>(`${base(org)}/staff`, body),
  update: (org: string, id: string, body: Partial<StaffBody>) =>
    apiPatch<StaffMember>(`${base(org)}/staff/${id}`, body),
  setBranches: (org: string, id: string, branchIds: string[], primary: string | null) =>
    apiPut<StaffMember>(`${base(org)}/staff/${id}/branches`, { branch_ids: branchIds, primary_branch_id: primary }),
  setSkills: (org: string, id: string, serviceIds: string[]) =>
    apiPut<StaffMember>(`${base(org)}/staff/${id}/skills`, { service_ids: serviceIds }),
}

// --------------------------------------------------------------------------- products and mapping
export interface ProductBody {
  name: string
  brand?: string | null
  kind: 'consumable' | 'retail'
  base_unit: string
  pack_size?: string | null
  status?: string
}

export const productApi = {
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<Product>>(`${base(org)}/products`, { params, ...(signal ? { signal } : {}) }),
  create: (org: string, body: ProductBody) => apiPost<Product>(`${base(org)}/products`, body),
  update: (org: string, id: string, body: Partial<ProductBody>) =>
    apiPatch<Product>(`${base(org)}/products/${id}`, body),
  groups: (org: string, signal?: AbortSignal) =>
    apiGet<ProductGroup[]>(`${base(org)}/product-groups`, signal ? { signal } : undefined),
  createGroup: (org: string, body: { name: string; base_unit: string; status?: string; product_ids: string[] }) =>
    apiPost<ProductGroup>(`${base(org)}/product-groups`, body),
  setGroupMembers: (org: string, id: string, productIds: string[]) =>
    apiPut<ProductGroup>(`${base(org)}/product-groups/${id}/members`, { product_ids: productIds }),
}

export const mappingApi = {
  list: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Page<MappingLine>>(`${base(org)}/service-mappings`, { params, ...(signal ? { signal } : {}) }),
  create: (org: string, body: MappingCreateBody) => apiPost<MappingLine>(`${base(org)}/service-mappings`, body),
  approve: (org: string, id: string) => apiPost<MappingLine>(`${base(org)}/service-mappings/${id}/approve`),
  archive: (org: string, id: string) => apiPost<MappingLine>(`${base(org)}/service-mappings/${id}/archive`),
  effective: (org: string, serviceId: string, params: Params, signal?: AbortSignal) =>
    apiGet<EffectiveMapping>(`${base(org)}/services/${serviceId}/effective-mapping`, {
      params,
      ...(signal ? { signal } : {}),
    }),
  service: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<Service>(`${base(org)}/services/${id}`, signal ? { signal } : undefined),
}
