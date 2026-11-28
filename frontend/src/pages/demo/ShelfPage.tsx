import { Camera } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { NeedBranch, PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useBranchProducts } from '@/components/inventory/useProducts'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { visionApi } from '@/services/demoService'
import type { VisionAccuracy } from '@/types/demo'

export const photoPath = (id: string) => `/shelf/photos/${id}`

const pct = (value: number | null) => (value === null ? '—' : `${Math.round(value * 100)}%`)

/** Accuracy against people's verified counts: only verified counts can be measured, and the true value is shown. */
export function AccuracyPanel({ accuracy }: { accuracy: VisionAccuracy }) {
  const { t } = useTranslation()
  if (accuracy.verified === 0) {
    return <p className="text-sm text-muted-foreground">{t('demo.shelf.accuracyEmpty')}</p>
  }
  return (
    <dl className="grid gap-3 text-sm sm:grid-cols-3">
      <div>
        <dt className="text-muted-foreground">{t('demo.shelf.verifiedCounts')}</dt>
        <dd className="text-lg font-semibold">
          {accuracy.verified}{' '}
          <span className="text-xs font-normal text-muted-foreground">
            ({accuracy.unverified} {t('demo.shelf.unverifiedCounts').toLowerCase()})
          </span>
        </dd>
      </div>
      <div>
        <dt className="text-muted-foreground">{t('demo.shelf.withinOne')}</dt>
        <dd className="text-lg font-semibold">
          {pct(accuracy.within_one_rate)}{' '}
          <span className="text-xs font-normal text-muted-foreground">
            ({t('demo.shelf.target')} {pct(accuracy.target_within_one)})
          </span>
        </dd>
      </div>
      <div>
        <dt className="text-muted-foreground">{t('demo.shelf.meanError')}</dt>
        <dd className="text-lg font-semibold">{accuracy.mean_absolute_error}</dd>
      </div>
      <div>
        <dt className="text-muted-foreground">{t('demo.shelf.confirmed')}</dt>
        <dd className="font-semibold">{accuracy.confirmed}</dd>
      </div>
      <div>
        <dt className="text-muted-foreground">{t('demo.shelf.corrected')}</dt>
        <dd className="font-semibold">{accuracy.corrected}</dd>
      </div>
    </dl>
  )
}

function Zones({ org, branch }: { org: string; branch: string }) {
  const { t } = useTranslation()
  const permissions = usePermissions()
  const canEdit = permissions.can(Perm.INVENTORY_ADJUST, branch)
  const zones = useResource((signal) => visionApi.zones(org, branch, signal), [org, branch], !!org)
  const products = useBranchProducts(branch)
  const [productId, setProductId] = useState('')
  const [name, setName] = useState('')
  const [box, setBox] = useState({ x0: '0', y0: '0', x1: '0.5', y1: '1' })
  const save = useAction()
  const retire = useAction()
  const nameOf = (id: string) => products.data?.items.find((p) => p.product_id === id)?.product_name ?? ''
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void save
      .run(() => visionApi.createZone(org, branch, { product_id: productId, name: name.trim(), ...box }))
      .then((ok) => {
        if (ok) {
          setName('')
          zones.reload()
        }
      })
  }
  const fields = ['x0', 'y0', 'x1', 'y1'] as const
  return (
    <section className="space-y-3 rounded-2xl border bg-card p-5 shadow-card" aria-labelledby="zones-heading">
      <div>
        <h2 id="zones-heading" className="text-base font-semibold">
          {t('demo.shelf.zonesTitle')}
        </h2>
        <p className="text-sm text-muted-foreground">{t('demo.shelf.zonesHelp')}</p>
      </div>
      <DataBoundary
        resource={zones}
        isEmpty={(rows) => rows.length === 0}
        emptyTitle={t('demo.shelf.noZones')}
        loadFailed={t('demo.common.loadFailed')}
      >
        {(rows) => (
          <ul className="space-y-2">
            {rows.map((z) => (
              <li
                key={z.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 text-sm"
              >
                <span>
                  <span className="font-medium">{z.name}</span> · {nameOf(z.product_id)}{' '}
                  <span className="text-muted-foreground">
                    ({z.x0}, {z.y0}) – ({z.x1}, {z.y1})
                  </span>
                </span>
                {canEdit ? (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={retire.busy}
                    onClick={() =>
                      void retire.run(() => visionApi.retireZone(org, branch, z.id)).then((ok) => ok && zones.reload())
                    }
                  >
                    {t('demo.shelf.retire')}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>
      <FormError error={retire.failure} />
      {canEdit ? (
        <form onSubmit={submit} className="grid gap-3 md:grid-cols-4 md:items-end">
          <SelectField
            label={t('demo.shelf.product')}
            value={productId}
            onChange={(e) => setProductId(e.target.value)}
            required
          >
            <option value="">{t('demo.shelf.chooseProduct')}</option>
            {products.data?.items.map((p) => (
              <option key={p.product_id} value={p.product_id}>
                {p.product_name}
              </option>
            ))}
          </SelectField>
          <FormField label={t('demo.shelf.zoneName')} value={name} onChange={(e) => setName(e.target.value)} required />
          <div className="grid grid-cols-4 gap-2 md:col-span-2">
            {fields.map((f) => (
              <FormField
                key={f}
                label={t(`demo.shelf.${f}`)}
                inputMode="decimal"
                value={box[f]}
                onChange={(e) => setBox({ ...box, [f]: e.target.value })}
                required
              />
            ))}
          </div>
          <Button type="submit" disabled={save.busy || !productId || !name.trim()}>
            {t('demo.shelf.addZone')}
          </Button>
          <div className="md:col-span-4">
            <FormError error={save.failure} />
          </div>
        </form>
      ) : null}
    </section>
  )
}

function Upload({ org, branch, onUploaded }: { org: string; branch: string; onUploaded: () => void }) {
  const { t } = useTranslation()
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const action = useAction()
  useEffect(() => {
    if (!file) return
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!file) return
    void action
      .run(() => visionApi.upload(org, branch, file))
      .then((ok) => {
        if (ok) {
          setFile(null)
          setPreview(null)
          onUploaded()
        }
      })
  }
  return (
    <form onSubmit={submit} className="grid gap-4 rounded-3xl border bg-card p-5 shadow-card md:grid-cols-[minmax(0,1fr)_240px]">
      <div className="space-y-3">
        <p className="text-xs font-medium tracking-[0.14em] text-[var(--copper)] uppercase">Real photo input</p>
        <h2 className="text-xl font-semibold">{t('demo.shelf.uploadTitle')}</h2>
        <p className="max-w-xl text-sm text-muted-foreground">{t('demo.shelf.uploadHelp')}</p>
        <label className="block text-sm font-medium">
          {t('demo.shelf.file')}
          <input
            type="file"
            accept="image/jpeg,image/png"
            className="mt-2 block w-full rounded-xl border bg-background px-3 py-2 text-sm file:mr-3 file:rounded-lg file:border-0 file:bg-muted file:px-3 file:py-2 file:text-sm file:font-medium"
            onChange={(e) => {
              const next = e.target.files?.[0] ?? null
              setFile(next)
              if (!next) setPreview(null)
            }}
          />
        </label>
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={action.busy || !file}>
            <Camera className="mr-2 h-4 w-4" aria-hidden />
            {t('demo.shelf.upload')}
          </Button>
          {action.done ? <span role="status">{t('demo.shelf.uploaded')}</span> : null}
        </div>
        <FormError error={action.failure} />
      </div>
      <div className="grid min-h-44 place-items-center overflow-hidden rounded-2xl border bg-[var(--sunken)]">
        {preview ? (
          <img src={preview} alt="Selected shelf photo preview" className="h-44 w-full object-contain" />
        ) : (
          <div className="px-5 text-center">
            <Camera className="mx-auto size-7 text-muted-foreground" aria-hidden="true" />
            <p className="mt-2 text-xs text-muted-foreground">Preview appears here</p>
          </div>
        )}
      </div>
    </form>
  )
}

/** Stage 11 demo: draw shelf zones, upload a photo, see the queue and how counts fared against people. */
export function ShelfPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('demo.nav.shelf')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  return (
    <section className="space-y-5">
      <PageHeader title={t('demo.shelf.title')} description={t('demo.shelf.description')} />
      <NeedBranch>{(branch) => <ShelfBody org={org} branch={branch} language={i18n.language} />}</NeedBranch>
    </section>
  )
}

function ShelfBody({ org, branch, language }: { org: string; branch: string; language: string }) {
  const { t } = useTranslation()
  const photos = useResource((signal) => visionApi.photos(org, branch, signal), [org, branch], !!org)
  const accuracy = useResource((signal) => visionApi.accuracy(org, branch, signal), [org, branch], !!org)
  const retry = useAction()
  const when = (iso: string) => new Date(iso).toLocaleString(language)
  return (
    <div className="space-y-5">
      <Zones org={org} branch={branch} />
      <Upload org={org} branch={branch} onUploaded={photos.reload} />
      <section className="space-y-3 rounded-2xl border bg-card p-5 shadow-card">
        <h2 className="text-base font-semibold">{t('demo.shelf.photosTitle')}</h2>
        <DataBoundary
          resource={photos}
          isEmpty={(rows) => rows.length === 0}
          emptyTitle={t('demo.shelf.noPhotos')}
          loadFailed={t('demo.common.loadFailed')}
        >
          {(rows) => (
            <ul className="space-y-2">
              {rows.map((p) => (
                <li
                  key={p.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 text-sm"
                >
                  <span>
                    {t('demo.shelf.uploadedAt')} {when(p.uploaded_at)}{' '}
                    <span className="text-muted-foreground">
                      · {t('demo.shelf.retainUntil')} {when(p.retain_until)}
                    </span>
                    {p.reject_reason ? <span className="block text-muted-foreground">{p.reject_reason}</span> : null}
                  </span>
                  <span className="flex items-center gap-2">
                    <Badge variant={p.status === 'done' ? 'default' : 'outline'}>
                      {t(`demo.shelf.photoStatus.${p.status}`, { defaultValue: p.status })}
                    </Badge>
                    {p.status === 'failed' ? (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={retry.busy}
                        onClick={() =>
                          void retry.run(() => visionApi.retry(org, branch, p.id)).then((ok) => ok && photos.reload())
                        }
                      >
                        Retry
                      </Button>
                    ) : null}
                    <Link className="underline underline-offset-4" to={photoPath(p.id)}>
                      {t('demo.shelf.open')}
                    </Link>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </DataBoundary>
      </section>
      <section className="space-y-3 rounded-2xl border bg-card p-5 shadow-card">
        <h2 className="text-base font-semibold">{t('demo.shelf.accuracyTitle')}</h2>
        <DataBoundary
          resource={accuracy}
          isEmpty={() => false}
          emptyTitle={t('demo.shelf.accuracyEmpty')}
          loadFailed={t('demo.common.loadFailed')}
        >
          {(a) => <AccuracyPanel accuracy={a} />}
        </DataBoundary>
      </section>
    </div>
  )
}
