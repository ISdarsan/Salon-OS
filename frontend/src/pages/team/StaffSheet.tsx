import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { usePermissions } from '@/features/permissions/usePermissions'
import type { FieldError } from '@/lib/forms'
import { Perm } from '@/lib/permissions'
import { staffApi } from '@/services/phase3Service'
import type { Service, StaffDesignation, StaffMember } from '@/types/api'

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

interface StaffSheetProps {
  organizationId: string
  member: StaffMember | null
  designations: StaffDesignation[]
  services: Service[]
  onClose: () => void
  onSaved: () => void
}

/** Create or edit a staff member. Branch assignment and services are saved separately, as the API does. */
export function StaffSheet({ organizationId, member, designations, services, onClose, onSaved }: StaffSheetProps) {
  const { t } = useTranslation()
  const { branches: allBranches } = useBranch()
  const permissions = usePermissions()
  const isOwner = permissions.can(Perm.STAFF_MANAGE)
  // D-05: a Manager with Staff administration works only with the branches where they hold it (the server enforces it).
  const canManage = isOwner || permissions.canAnywhere(Perm.USER_MANAGE_STAFF)
  const branches = isOwner ? allBranches : allBranches.filter((b) => permissions.can(Perm.USER_MANAGE_STAFF, b.id))
  const creating = member === null
  const readOnly = !creating && !canManage

  const [fullName, setFullName] = useState(member?.full_name ?? '')
  const [displayName, setDisplayName] = useState(member?.display_name ?? '')
  const [designationId, setDesignationId] = useState(member?.designation_id ?? '')
  const [phone, setPhone] = useState(member?.phone ?? '')
  const [email, setEmail] = useState(member?.email ?? '')
  const [status, setStatus] = useState(member?.status ?? 'active')
  const [branchIds, setBranchIds] = useState<string[]>(member?.branch_ids ?? [])
  const [primary, setPrimary] = useState(member?.primary_branch_id ?? '')
  const [serviceIds, setServiceIds] = useState<string[]>(member?.service_ids ?? [])
  const [errors, setErrors] = useState<{ name?: FieldError; email?: FieldError }>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [failure, setFailure] = useState<unknown>(null)

  const run = async (label: string, action: () => Promise<unknown>, closeAfter = true) => {
    setBusy(label)
    setFailure(null)
    try {
      await action()
      if (closeAfter) onSaved()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(null)
    }
  }

  const toggle = (list: string[], id: string, on: boolean) => (on ? [...list, id] : list.filter((x) => x !== id))
  const effectivePrimary = branchIds.includes(primary) ? primary : ''

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const nameError: FieldError = fullName.trim() ? null : { key: 'team.form.nameRequired' }
    const emailError: FieldError = email.trim() && !EMAIL.test(email.trim()) ? { key: 'team.form.emailInvalid' } : null
    setErrors({ name: nameError, email: emailError })
    if (nameError || emailError) return
    const body = {
      full_name: fullName.trim(),
      display_name: displayName.trim() || null,
      designation_id: designationId || null,
      phone: phone.trim() || null,
      email: email.trim() || null,
      status,
    }
    void run('save', () =>
      creating
        ? staffApi.create(organizationId, {
            ...body,
            branch_ids: branchIds,
            primary_branch_id: effectivePrimary || null,
            service_ids: serviceIds,
          })
        : staffApi.update(organizationId, member.id, body),
    )
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{creating ? t('team.form.newTitle') : member.full_name}</SheetTitle>
          <SheetDescription>{readOnly ? t('team.form.readOnly') : t('team.form.editTitle')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-4 px-4 pb-6" onSubmit={submit} noValidate>
          <FormField
            label={t('team.form.fullName')}
            value={fullName}
            disabled={readOnly}
            error={errors.name}
            onChange={(e) => setFullName(e.target.value)}
          />
          <FormField
            label={t('team.form.displayName')}
            value={displayName}
            disabled={readOnly}
            onChange={(e) => setDisplayName(e.target.value)}
          />
          <SelectField
            label={t('team.form.designation')}
            value={designationId}
            disabled={readOnly}
            onChange={(e) => setDesignationId(e.target.value)}
          >
            <option value="">{t('actions.notSet')}</option>
            {designations
              .filter((d) => d.status === 'active' || d.id === designationId)
              .map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
          </SelectField>
          {readOnly && !member.phone && !member.email ? (
            <p className="text-xs text-muted-foreground">{t('team.form.contactHidden')}</p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                label={t('team.form.phone')}
                value={phone}
                disabled={readOnly}
                inputMode="tel"
                onChange={(e) => setPhone(e.target.value)}
              />
              <FormField
                label={t('team.form.email')}
                value={email}
                disabled={readOnly}
                error={errors.email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
          )}
          <SelectField
            label={t('team.form.status')}
            value={status}
            disabled={readOnly}
            onChange={(e) => setStatus(e.target.value)}
          >
            {(['active', 'inactive', 'archived'] as const).map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </SelectField>

          <fieldset className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
            <legend className="px-1 text-sm font-medium">{t('team.form.branches')}</legend>
            {branches.map((branch) => (
              <CheckField
                key={branch.id}
                label={branch.name}
                checked={branchIds.includes(branch.id)}
                disabled={readOnly}
                onChange={(e) => setBranchIds(toggle(branchIds, branch.id, e.target.checked))}
              />
            ))}
            <SelectField
              label={t('team.form.primaryBranch')}
              value={effectivePrimary}
              disabled={readOnly || branchIds.length === 0}
              onChange={(e) => setPrimary(e.target.value)}
            >
              <option value="">{t('actions.notSet')}</option>
              {branches
                .filter((b) => branchIds.includes(b.id))
                .map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
            </SelectField>
            {!creating && !readOnly ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy !== null}
                onClick={() =>
                  void run(
                    'branches',
                    () => staffApi.setBranches(organizationId, member.id, branchIds, effectivePrimary || null),
                    false,
                  )
                }
              >
                {t('team.form.saveBranches')}
              </Button>
            ) : null}
          </fieldset>

          <fieldset className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
            <legend className="px-1 text-sm font-medium">{t('team.form.skills')}</legend>
            {services.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('team.form.noServices')}</p>
            ) : null}
            <div className="max-h-48 space-y-2 overflow-y-auto">
              {services.map((service) => (
                <CheckField
                  key={service.id}
                  label={service.name}
                  checked={serviceIds.includes(service.id)}
                  disabled={readOnly}
                  onChange={(e) => setServiceIds(toggle(serviceIds, service.id, e.target.checked))}
                />
              ))}
            </div>
            {!creating && !readOnly ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={busy !== null}
                onClick={() =>
                  void run('skills', () => staffApi.setSkills(organizationId, member.id, serviceIds), false)
                }
              >
                {t('team.form.saveSkills')}
              </Button>
            ) : null}
          </fieldset>

          <FormError error={failure} />
          <div className="flex gap-2">
            {!readOnly ? (
              <Button type="submit" disabled={busy !== null}>
                {busy === 'save' ? t('actions.saving') : creating ? t('team.form.create') : t('actions.save')}
              </Button>
            ) : null}
            <Button type="button" variant="outline" onClick={onClose}>
              {t('actions.close')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}
