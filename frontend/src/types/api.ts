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
