import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { NeedBranch, PageHeader } from '@/components/inventory/ui'
import { Badge } from '@/components/ui/badge'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { visionApi } from '@/services/demoService'

/** The private photo is fetched with the caller's token and shown from a temporary URL that is released afterwards. */
function PhotoImage({ org, branch, photoId }: { org: string; branch: string; photoId: string }) {
  const { t } = useTranslation()
  const [url, setUrl] = useState<string | null>(null)
  const [gone, setGone] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    let made: string | null = null
    visionApi
      .image(org, branch, photoId, controller.signal)
      .then((blob) => {
        made = URL.createObjectURL(blob)
        setUrl(made)
      })
      .catch(() => {
        if (!controller.signal.aborted) setGone(true)
      })
    return () => {
      controller.abort()
      if (made) URL.revokeObjectURL(made)
    }
  }, [org, branch, photoId])
  if (gone) return <p className="text-sm text-muted-foreground">{t('demo.photo.imageUnavailable')}</p>
  if (!url) return null
  return <img src={url} alt={t('demo.photo.image')} className="max-h-96 rounded-xl border object-contain" />
}

/** One photo with the count per zone next to what the ledger says, and whether a person has verified it. */
export function ShelfPhotoPage() {
  const { t } = useTranslation()
  useDocumentTitle('demo.nav.shelf')
  const { photoId = '' } = useParams()
  return (
    <section className="space-y-5">
      <PageHeader title={t('demo.photo.title')} description={t('demo.shelf.description')} />
      <NeedBranch>{(branch) => <PhotoBody branch={branch} photoId={photoId} />}</NeedBranch>
    </section>
  )
}

function PhotoBody({ branch, photoId }: { branch: string; photoId: string }) {
  const { t } = useTranslation()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const photo = useResource((signal) => visionApi.photo(org, branch, photoId, signal), [org, branch, photoId], !!org)
  return (
    <div className="space-y-4">
      <Link className="text-sm underline underline-offset-4" to="/shelf">
        {t('demo.common.back')}
      </Link>
      <DataBoundary
        resource={photo}
        isEmpty={() => false}
        emptyTitle={t('demo.photo.noObservations')}
        loadFailed={t('demo.common.loadFailed')}
      >
        {(p) => (
          <div className="space-y-4">
            <div className="flex items-center gap-2">
              <Badge variant={p.status === 'done' ? 'default' : 'outline'}>
                {t(`demo.shelf.photoStatus.${p.status}`, { defaultValue: p.status })}
              </Badge>
              {p.model_version ? <span className="text-xs text-muted-foreground">{p.model_version}</span> : null}
            </div>
            {p.reject_reason ? (
              <p role="alert" className="rounded-md border p-3 text-sm">
                {t('demo.photo.rejected', { reason: p.reject_reason })}
              </p>
            ) : null}
            {p.deleted_at ? (
              <p className="text-sm text-muted-foreground">{t('demo.photo.imageUnavailable')}</p>
            ) : (
              <PhotoImage org={org} branch={branch} photoId={p.id} />
            )}
            {p.observations.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('demo.photo.noObservations')}</p>
            ) : (
              <div className="overflow-x-auto rounded-2xl border bg-card shadow-card">
                <table className="w-full text-sm">
                  <thead className="text-left text-muted-foreground">
                    <tr>
                      <th className="p-3">{t('demo.photo.zone')}</th>
                      <th className="p-3">{t('demo.photo.product')}</th>
                      <th className="p-3">{t('demo.photo.counted')}</th>
                      <th className="p-3">{t('demo.photo.ledger')}</th>
                      <th className="p-3">{t('demo.photo.verified')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {p.observations.map((o) => (
                      <tr key={o.observation_id} className="border-t">
                        <td className="p-3">{o.zone_name ?? t('demo.common.none')}</td>
                        <td className="p-3">{o.product_name}</td>
                        <td className="p-3 font-semibold">
                          {o.counted_units}
                          {o.mean_score !== null ? (
                            <span className="ml-1 text-xs font-normal text-muted-foreground">
                              ({t('demo.photo.confidence')} {Math.round(o.mean_score * 100)}%)
                            </span>
                          ) : null}
                        </td>
                        <td className="p-3">{o.ledger_quantity}</td>
                        <td className="p-3">
                          {o.verified_units === null ? (
                            <span className="text-muted-foreground">{t('demo.photo.notVerified')}</span>
                          ) : (
                            <span className="font-semibold">{o.verified_units}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="text-sm text-muted-foreground">{p.note}</p>
            <p className="text-sm">
              {t('demo.photo.verify')}{' '}
              <Link className="underline underline-offset-4" to="/cases">
                {t('demo.nav.cases')}
              </Link>
            </p>
          </div>
        )}
      </DataBoundary>
    </div>
  )
}
