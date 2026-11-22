import { NAV_GROUP_ORDER, NAV_ITEMS, navGroupOf, type NavGroupKey, type NavItem } from '@/config/navigation'
import { usePermissions } from '@/features/permissions/usePermissions'

/** The entries this person may see, in display groups. Visibility only; routes and the API still enforce access. */
export function useVisibleNav(): { group: NavGroupKey; items: NavItem[] }[] {
  const permissions = usePermissions()
  const visible = NAV_ITEMS.filter(
    (item) =>
      (item.roles === undefined || permissions.hasAnyRole(item.roles)) &&
      (item.permission === undefined || permissions.canAnywhere(item.permission)) &&
      (item.anyPermission === undefined || item.anyPermission.some((p) => permissions.canAnywhere(p))),
  )
  return NAV_GROUP_ORDER.map((group) => ({
    group,
    items: visible.filter((item) => navGroupOf(item.id) === group),
  })).filter((entry) => entry.items.length > 0)
}
