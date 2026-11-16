/** Shapes returned by the SalonOS backend (kept in step with backend/app/schemas). */

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface Profile {
  id: string
  full_name: string | null
  email: string | null
}

export interface Organization {
  id: string
  name: string
  slug: string
  status: string
}

/** One grant. branch_id is null for organization-wide access. */
export interface Membership {
  organization_id: string
  branch_id: string | null
  role_key: string
  permissions: string[]
}

export interface Me {
  profile: Profile
  organizations: Organization[]
  memberships: Membership[]
}

export interface Branch {
  id: string
  organization_id: string
  name: string
  branch_code: string
  address: string | null
  city: string | null
  state: string | null
  country: string | null
  status: string
  created_at: string
  updated_at: string
}

// --------------------------------------------------------------------------- Phase 3: catalogue, staff, products, mapping
export type ServiceStatus = 'draft' | 'active' | 'inactive' | 'archived'
export type Audience = 'all' | 'women' | 'men'
export type VariantType = 'standard' | 'hair_length' | 'area' | 'quantity' | 'other'
export type Unit = 'g' | 'ml' | 'piece' | 'kit'
export type QuantityMode = 'fixed' | 'range' | 'actual' | 'excluded'

export interface ServiceCategory {
  id: string
  name: string
  sort_order: number
  status: string
}

/** Money arrives as decimal strings (never floats). null = not yet known. */
export interface ServiceVariant {
  id: string
  service_id: string
  label: string | null
  variant_type: VariantType
  sort_order: number
  regular_price: string | null
  member_price: string | null
  member_available: boolean
  is_starting_price: boolean
  duration_minutes: number | null
  status: ServiceStatus
}

export interface Service {
  id: string
  organization_id: string
  category_id: string | null
  name: string
  audience: Audience
  description: string | null
  duration_minutes: number | null
  buffer_minutes: number
  is_best_seller: boolean
  status: ServiceStatus
  source: string
  source_reference: string | null
  variants: ServiceVariant[]
  missing_price: boolean
  missing_duration: boolean
}

export interface VariantInput {
  label: string | null
  variant_type: VariantType
  sort_order: number
  regular_price: string | null
  member_price: string | null
  member_available: boolean
  is_starting_price: boolean
  duration_minutes: number | null
}

export interface ServiceCreateBody {
  name: string
  category_id: string | null
  audience: Audience
  description?: string | null
  duration_minutes: number | null
  is_best_seller: boolean
  status: ServiceStatus
  variants: VariantInput[]
}

export interface StaffDesignation {
  id: string
  name: string
  sort_order: number
  status: string
}

export interface StaffMember {
  id: string
  full_name: string
  display_name: string | null
  designation_id: string | null
  user_profile_id: string | null
  phone: string | null
  email: string | null
  joined_on: string | null
  status: string
  branch_ids: string[]
  primary_branch_id: string | null
  service_ids: string[]
}

export interface Product {
  id: string
  name: string
  brand: string | null
  product_line: string | null
  kind: 'consumable' | 'retail'
  base_unit: Unit
  pack_size: string | null
  sku: string | null
  barcode: string | null
  shade_code: string | null
  status: ServiceStatus
  source: string
}

export interface ProductGroup {
  id: string
  name: string
  description: string | null
  base_unit: Unit
  status: ServiceStatus
  product_ids: string[]
}

export interface MappingLine {
  id: string
  branch_id: string | null
  service_id: string
  variant_id: string | null
  product_id: string | null
  product_group_id: string | null
  quantity_mode: QuantityMode
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  unit: Unit | null
  effective_from: string
  effective_to: string | null
  status: 'draft' | 'active' | 'archived'
  source: string
  source_text: string | null
  notes: string | null
  approved_at: string | null
}

export interface MappingCreateBody {
  service_id: string
  variant_id: string | null
  branch_id: string | null
  product_id: string | null
  product_group_id: string | null
  quantity_mode: QuantityMode
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  effective_from: string | null
  effective_to: string | null
  notes: string | null
}

export interface ResolvedComponent {
  line_id: string
  product_id: string | null
  product_group_id: string | null
  quantity_mode: QuantityMode
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  unit: Unit | null
  scope: 'branch' | 'organization'
  variant_specific: boolean
  needs_entry: boolean
}

export interface EffectiveMapping {
  service_id: string
  branch_id: string | null
  variant_id: string | null
  on: string
  components: ResolvedComponent[]
}
