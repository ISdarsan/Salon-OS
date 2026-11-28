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
import type { ZoneObservation } from '@/types/demo'

/** The private photo is fetched with the caller's token and shown from a temporary URL that is released afterwards. */
function PhotoImage({ org, branch, photoId, observations }: { org: string; branch: string; photoId: string; observations: ZoneObservation[] }) {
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
  if (!url) return <div className="skeleton h-96 max-h-[60vh] w-full max-w-3xl rounded-2xl" aria-label="Loading photo" />
  const boxes = observations.flatMap((observation) =>
    Array.isArray(observation.boxes)
      ? observation.boxes.flatMap((box) =>
          Array.isArray(box) && box.length >= 4
            ? [{ x0: Number(box[0]), y0: Number(box[1]), x1: Number(box[2]), y1: Number(box[3]) }]
            : [],
        )
      : [],
  )
  return (
    <div className="relative mx-auto inline-block max-w-full overflow-hidden rounded-2xl border bg-[var(--sunken)] shadow-raised">
      <img src={url} alt={t('demo.photo.image')} className="block max-h-[60vh] w-auto max-w-full object-contain" />
      {boxes.length > 0 ? (
        <svg
          aria-label="Detected unit boxes"
          className="pointer-events-none absolute inset-0 h-full w-full"
          viewBox="0 0 1 1"
          preserveAspectRatio="none"
        >
          {boxes.map((box, index) => (
            <rect
              key={`${box.x0}-${box.y0}-${index}`}
              x={box.x0}
              y={box.y0}
              width={Math.max(0, box.x1 - box.x0)}
              height={Math.max(0, box.y1 - box.y0)}
              fill="none"
              stroke="oklch(0.75 0.16 85)"
              strokeWidth="0.006"
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
      ) : null}
      {boxes.length > 0 ? (
        <span className="absolute right-3 bottom-3 rounded-full border border-white/20 bg-sidebar px-3 py-1.5 text-xs font-medium text-sidebar-foreground shadow-raised">
          {boxes.length} detections
        </span>
      ) : null}
    </div>
  )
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
              <PhotoImage org={org} branch={branch} photoId={p.id} observations={p.observations} />
            )}
            {p.observations.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('demo.photo.noObservations')}</p>
            ) : (
              <section className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(280px,0.42fr)]">
                {p.observations.map((o) => {
                  const ledger = Number(o.ledger_quantity)
                  const difference = Number.isFinite(ledger) ? ledger - o.counted_units : null
                  return (
                    <div key={o.observation_id} className="relative overflow-hidden rounded-3xl border bg-card p-5 shadow-card">
                      <div aria-hidden="true" className="absolute top-0 right-0 h-24 w-24 rounded-bl-full bg-[var(--copper)]/7" />
                      <p className="text-xs font-medium tracking-[0.14em] text-[var(--copper)] uppercase">Shelf discrepancy</p>
                      <p className="mt-2 text-xl font-semibold">{o.product_name}</p>
                      <div className="mt-4 grid grid-cols-3 items-end gap-3">
                        <div>
                          <p className="text-xs text-muted-foreground">{t('demo.photo.counted')}</p>
                          <p className="mt-1 text-3xl font-semibold tabular-nums">{o.counted_units}</p>
                        </div>
                        <div className="text-center text-2xl text-muted-foreground">→</div>
                        <div className="text-right">
                          <p className="text-xs text-muted-foreground">{t('demo.photo.ledger')}</p>
                          <p className="mt-1 text-3xl font-semibold tabular-nums">{o.ledger_quantity}</p>
                        </div>
                      </div>
                      {difference !== null ? (
                        <p className="mt-4 border-t pt-3 text-sm">
                          <span className="font-semibold tabular-nums">{difference}</span>{' '}
                          <span className="text-muted-foreground">{difference === 1 ? 'unit' : 'units'} below or above ledger, before person verification</span>
                        </p>
                      ) : null}
                    </div>
                  )
                })}
              </section>
            )}
            {p.observations.length > 0 ? (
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
            ) : null}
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
