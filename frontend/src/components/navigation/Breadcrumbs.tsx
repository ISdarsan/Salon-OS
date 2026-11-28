import type { ParseKeys } from 'i18next'
import { Link, useMatches } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useOrganization } from '@/features/organization/useOrganization'

export interface RouteHandle {
  /** Translation key shown in the breadcrumb trail for this route. */
  crumb?: ParseKeys
}

/** Trail built from the matched routes' `handle.crumb`, starting at the organization. */
export function Breadcrumbs() {
  const { t } = useTranslation()
  const { current } = useOrganization()
  const crumbs = useMatches().flatMap((match) => {
    const handle = match.handle as RouteHandle | undefined
    return handle?.crumb ? [{ key: handle.crumb, to: match.pathname }] : []
  })

  if (!current && crumbs.length === 0) return null

  return (
    <nav aria-label={t('common.breadcrumb')} className="min-w-0 text-sm">
      <ol className="flex min-w-0 items-center gap-2 text-muted-foreground">
        {current ? <li className="truncate max-sm:hidden">{current.name}</li> : null}
        {crumbs.map((crumb, index) => {
          const isLast = index === crumbs.length - 1
          return (
            <li key={crumb.to} className="flex min-w-0 items-center gap-2">
              {current || index > 0 ? (
                <span aria-hidden="true" className={index === 0 ? 'max-sm:hidden' : undefined}>
                  /
                </span>
              ) : null}
              {isLast ? (
                <span aria-current="page" className="truncate font-medium text-foreground">
                  {t(crumb.key)}
                </span>
              ) : (
                <Link to={crumb.to} className="truncate hover:text-foreground">
                  {t(crumb.key)}
                </Link>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
