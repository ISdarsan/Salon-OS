import { Truck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { inventoryApi } from '@/services/inventoryService'

/** Suppliers. Nothing is pre-filled: names, contacts and terms come from the salon. */
export function SuppliersPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.suppliers')
  const { current } = useOrganization()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const canManage = permissions.can(Perm.INVENTORY_SUPPLIER_MANAGE, null)
  const list = useResource((signal) => inventoryApi.suppliers(org, signal), [org], !!org)
  const [name, setName] = useState('')
  const [contact, setContact] = useState('')
  const [phone, setPhone] = useState('')
  const action = useAction()
  const toggle = useAction()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void action.run(async () => {
      await inventoryApi.createSupplier(org, {
        name: name.trim(),
        ...(contact.trim() ? { contact_name: contact.trim() } : {}),
        ...(phone.trim() ? { phone: phone.trim() } : {}),
      })
      setName('')
      setContact('')
      setPhone('')
      list.reload()
    })
  }
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.suppliers.title')} description={t('inventory.suppliers.description')} />
      {canManage ? (
        <form onSubmit={submit} className="grid max-w-3xl gap-3 rounded-xl border p-4 md:grid-cols-4 md:items-end">
          <FormField
            label={t('inventory.suppliers.name')}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <FormField
            label={t('inventory.suppliers.contact')}
            value={contact}
            onChange={(event) => setContact(event.target.value)}
          />
          <FormField
            label={t('inventory.suppliers.phone')}
            value={phone}
            onChange={(event) => setPhone(event.target.value)}
          />
          <Button type="submit" disabled={action.busy || name.trim() === ''}>
            {t('inventory.suppliers.add')}
          </Button>
          <div className="md:col-span-4">
            <FormError error={action.failure} />
          </div>
        </form>
      ) : null}
      <FormError error={toggle.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Truck}
        emptyTitle={t('inventory.suppliers.emptyTitle')}
        emptyDescription={t('inventory.suppliers.emptyDescription')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(page) => (
          <SimpleTable
            columns={[
              t('inventory.suppliers.name'),
              t('inventory.suppliers.contact'),
              t('inventory.suppliers.phone'),
              t('inventory.cols.state'),
              '',
            ]}
          >
            {page.items.map((s) => (
              <tr key={s.id} className="border-b last:border-0">
                <Td>{s.name}</Td>
                <Td>{s.contact_name ?? '—'}</Td>
                <Td>{s.phone ?? '—'}</Td>
                <Td>
                  <Badge variant={s.status === 'active' ? 'default' : 'outline'}>
                    {t(`inventory.suppliers.${s.status}`)}
                  </Badge>
                </Td>
                <Td>
                  {canManage ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        void toggle.run(async () => {
                          await inventoryApi.updateSupplier(org, s.id, {
                            status: s.status === 'active' ? 'inactive' : 'active',
                          })
                          list.reload()
                        })
                      }
                    >
                      {t(s.status === 'active' ? 'inventory.suppliers.deactivate' : 'inventory.suppliers.activate')}
                    </Button>
                  ) : null}
                </Td>
              </tr>
            ))}
          </SimpleTable>
        )}
      </DataBoundary>
    </section>
  )
}
