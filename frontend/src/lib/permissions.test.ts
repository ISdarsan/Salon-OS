import { describe, expect, it } from 'vitest'
import { defaultPortal, hasPermission, hasPermissionAnywhere, roleKeysIn } from '@/lib/permissions'
import type { Membership } from '@/types/api'

const ORG = 'org-1'
const OTHER_ORG = 'org-2'
const B1 = 'branch-1'
const B2 = 'branch-2'

const orgWide = (role: string, permissions: string[]): Membership => ({
  organization_id: ORG,
  branch_id: null,
  role_key: role,
  permissions,
})
const scoped = (role: string, branch: string, permissions: string[]): Membership => ({
  organization_id: ORG,
  branch_id: branch,
  role_key: role,
  permissions,
})

describe('hasPermission (mirrors the backend rules)', () => {
  const owner = [orgWide('owner', ['branch.read', 'branch.manage'])]
  const manager = [scoped('branch_manager', B1, ['branch.read'])]

  it('organization-wide grants satisfy organization- and branch-level checks', () => {
    expect(hasPermission(owner, 'branch.manage', ORG)).toBe(true)
    expect(hasPermission(owner, 'branch.read', ORG, B2)).toBe(true)
  })

  it('branch-scoped grants satisfy only their own branch, never an organization-level check', () => {
    expect(hasPermission(manager, 'branch.read', ORG, B1)).toBe(true)
    expect(hasPermission(manager, 'branch.read', ORG, B2)).toBe(false)
    expect(hasPermission(manager, 'branch.read', ORG)).toBe(false)
  })

  it('never crosses organizations or grants missing permissions', () => {
    expect(hasPermission(owner, 'branch.read', OTHER_ORG)).toBe(false)
    expect(hasPermission(owner, 'audit.read', ORG)).toBe(false)
    expect(hasPermission([], 'branch.read', ORG)).toBe(false)
  })

  it('hasPermissionAnywhere accepts branch-scoped grants too', () => {
    expect(hasPermissionAnywhere(manager, 'branch.read', ORG)).toBe(true)
    expect(hasPermissionAnywhere(manager, 'branch.manage', ORG)).toBe(false)
    expect(hasPermissionAnywhere(manager, 'branch.read', OTHER_ORG)).toBe(false)
  })
})

describe('roles and portals', () => {
  it('lists only known roles held in the organization, in priority order', () => {
    const memberships = [scoped('staff', B1, []), orgWide('owner', []), { ...orgWide('mystery', []) }]
    expect(roleKeysIn(memberships, ORG)).toEqual(['owner', 'staff'])
    expect(roleKeysIn(memberships, OTHER_ORG)).toEqual([])
  })

  it('sends each person to the highest-priority portal and nobody to a portal when roleless', () => {
    expect(defaultPortal(['staff', 'owner'])).toBe('/owner')
    expect(defaultPortal(['customer'])).toBe('/customer')
    expect(defaultPortal([])).toBeNull()
  })

  it('knows every active business role, so HR and the Accountant are not treated as having no salon', () => {
    for (const role of ['owner', 'branch_manager', 'hr', 'accountant', 'staff', 'customer']) {
      const held = roleKeysIn([orgWide(role, [])], ORG)
      expect(held).toEqual([role])
      expect(defaultPortal(held)).not.toBeNull()
    }
  })
})
