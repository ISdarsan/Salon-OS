import { useState, type FormEvent } from 'react'
import { useAcc } from '@/components/access/useAcc'
import { useAction } from '@/components/inventory/useAction'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { usePermissions } from '@/features/permissions/usePermissions'
import { Perm } from '@/lib/permissions'
import { accessApi } from '@/services/accessService'
import type { ProfileLookupResult, RoleOption } from '@/types/access'

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

interface Props {
  organizationId: string
  roles: RoleOption[]
  onClose: () => void
  onSaved: (profileId: string) => void
}

/** Give a role to a person who has already signed in. The server decides; this only collects the choice. */
export function AddAccessSheet({ organizationId, roles, onClose, onSaved }: Props) {
  const { t } = useAcc()
  const { branches } = useBranch()
  const permissions = usePermissions()
  const isOwner = permissions.can(Perm.USER_MANAGE)
  const [email, setEmail] = useState('')
  const [found, setFound] = useState<ProfileLookupResult | null>(null)
  const [roleKey, setRoleKey] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const lookup = useAction()
  const save = useAction()

  const assignable = roles.filter((r) => r.assignable && r.can_assign && r.kind !== 'delegation')
  const role = assignable.find((r) => r.key === roleKey) ?? null
  const usable = branches.filter((b) => (isOwner ? true : permissions.can(Perm.USER_MANAGE_STAFF, b.id)))
  const needsBranches = role !== null && role.scope === 'branch'

  const find = (event: FormEvent) => {
    event.preventDefault()
    void lookup.run(async () => setFound(await accessApi.lookup(organizationId, email.trim())))
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!found?.profile_id || !role) return
    const profileId = found.profile_id
    void save.run(async () => {
      await accessApi.assign(organizationId, {
        user_id: profileId,
        role_key: role.key,
        branch_ids: needsBranches ? chosen : [],
      })
      onSaved(profileId)
    })
  }
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]))

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{t('access.add.title')}</SheetTitle>
          <SheetDescription>{t('access.add.intro')}</SheetDescription>
        </SheetHeader>
        <div className="space-y-5 p-4">
          <form onSubmit={find} className="space-y-3" aria-label={t('access.add.find')}>
            <FormField
              label={t('access.add.email')}
              type="email"
              autoComplete="off"
              value={email}
              onChange={(event) => {
                setEmail(event.target.value)
                setFound(null)
              }}
            />
            <Button type="submit" disabled={lookup.busy || !EMAIL.test(email.trim())}>
              {lookup.busy ? t('access.add.finding') : t('access.add.find')}
            </Button>
            <FormError error={lookup.failure} />
          </form>
          {found && !found.found ? (
            <p role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
              {t('access.add.notFound')} {found.note}
            </p>
          ) : null}
          {found?.found ? (
            <form onSubmit={submit} className="space-y-4">
              <p role="status" className="text-sm">
                <strong>{t('access.add.found')}:</strong> {found.full_name ?? email}
                {found.already_has_access ? (
                  <span className="block text-muted-foreground">{t('access.add.alreadyHasAccess')}</span>
                ) : null}
              </p>
              <SelectField
                label={t('access.add.role')}
                value={roleKey}
                onChange={(event) => {
                  setRoleKey(event.target.value)
                  setChosen([])
                }}
              >
                <option value="">{t('access.add.chooseRole')}</option>
                {assignable.map((r) => (
                  <option key={r.key} value={r.key}>
                    {r.label}
                  </option>
                ))}
              </SelectField>
              {role?.key === 'owner' ? (
                <p role="alert" className="rounded-lg border border-destructive/40 p-3 text-sm text-destructive">
                  {t('access.add.ownerWarning')}
                </p>
              ) : null}
              {role && !needsBranches ? (
                <p className="text-sm text-muted-foreground">{t('access.add.organizationWideNote')}</p>
              ) : null}
              {needsBranches ? (
                <fieldset className="space-y-2">
                  <legend className="text-sm font-medium">{t('access.add.branches')}</legend>
                  <p className="text-xs text-muted-foreground">{t('access.add.branchesHelp')}</p>
                  {usable.map((b) => (
                    <CheckField
                      key={b.id}
                      label={b.name}
                      checked={chosen.includes(b.id)}
                      onChange={() => toggle(b.id)}
                    />
                  ))}
                </fieldset>
              ) : null}
              <FormError error={save.failure} />
              <Button type="submit" disabled={save.busy || !role || (needsBranches && chosen.length === 0)}>
                {save.busy ? t('access.add.saving') : t('access.add.submit')}
              </Button>
            </form>
          ) : null}
        </div>
      </SheetContent>
    </Sheet>
  )
}
