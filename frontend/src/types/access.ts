export type MembershipKind = 'business' | 'delegation' | 'legacy'
export type MembershipStatus = 'active' | 'suspended' | 'revoked'

export interface RoleOption {
  key: string
  label: string
  description: string | null
  scope: 'organization' | 'branch'
  assignable: boolean
  can_assign: boolean
  kind: MembershipKind
}

export interface AccessMembership {
  id: string
  role_key: string
  role_label: string
  kind: MembershipKind
  branch_id: string | null
  branch_name: string | null
  status: MembershipStatus
}

export interface AccessUser {
  profile_id: string
  full_name: string | null
  email: string | null
  staff_member_id: string | null
  memberships: AccessMembership[]
  summary_status: MembershipStatus | 'mixed'
  is_self: boolean
}

export interface AccessUserPage {
  items: AccessUser[]
  total: number
}

export interface ProfileLookupResult {
  found: boolean
  profile_id: string | null
  full_name: string | null
  already_has_access: boolean
  note: string
}

export interface ChangeResult {
  changed: string[]
  unchanged: string[]
  skipped: string[]
  message: string
}

export interface HistoryItem {
  occurred_at: string
  action: string
  actor_profile_id: string | null
  actor_name: string | null
  role_before: string | null
  role_after: string | null
  branch_before: string | null
  branch_after: string | null
  status_before: string | null
  status_after: string | null
  via: string | null
}

export interface LegacyRow {
  membership_id: string
  user_id: string
  full_name: string | null
  email: string | null
  role_key: string
  role_label: string
  organization_wide: boolean
  branch_id: string | null
  branch_name: string | null
  status: MembershipStatus
  suggested_role_key: string | null
  suggestion_note: string
  needs_branch_choice: boolean
}

export interface LegacyReport {
  dry_run: boolean
  rows: LegacyRow[]
  applied: string[]
  skipped: string[]
  created_memberships: number
  revoked_memberships: number
}

export interface CustomerLookupMatch {
  customer_id: string
  display_name: string
  phone_tail: string | null
  in_my_branches: boolean
}

export interface CustomerLookupResult {
  matches: CustomerLookupMatch[]
  note: string
}
