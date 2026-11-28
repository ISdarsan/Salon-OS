import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { useAction } from '@/components/inventory/useAction'
import { Button } from '@/components/ui/button'
import { useResource } from '@/hooks/useResource'
import { executeProposal } from '@/services/demoService'
import { inventoryApi } from '@/services/inventoryService'
import { staffApi } from '@/services/phase3Service'
import type { Proposal } from '@/types/agents'

const UNITS = ['g', 'kg', 'ml', 'l', 'piece', 'kit'] as const

/** What a person adds to an approved proposal, per action. Everything else comes from the proposal itself. */
function useParameters(proposal: Proposal, org: string) {
  const [state, setState] = useState<Record<string, string>>({
    decision: 'adjust',
    unit: 'piece',
  })
  const set = (key: string, value: string) => setState((s) => ({ ...s, [key]: value }))
  const suppliers = useResource(
    (signal) => inventoryApi.suppliers(org, signal),
    [org, proposal.id],
    proposal.action_key === 'inventory.reorder_review',
  )
  const staff = useResource(
    (signal) => staffApi.list(org, { branch_id: proposal.branch_id, limit: 200 }, signal),
    [org, proposal.id],
    proposal.action_key === 'scheduling.reassign_booking',
  )
  const build = (): Record<string, unknown> => {
    switch (proposal.action_key) {
      case 'inventory.shelf_recount': {
        const out: Record<string, unknown> = { decision: state.decision }
        if (state.seen) out.shelf_count_seen = Number(state.seen)
        if (state.decision === 'adjust') out.verified_quantity = state.verified
        return out
      }
      case 'scheduling.reassign_booking':
        return { staff_id: state.staff }
      case 'inventory.reorder_review':
        return {
          supplier_id: state.supplier,
          quantity: state.quantity,
          unit: state.unit,
          ...(state.cost ? { unit_cost: state.cost } : {}),
        }
      default:
        return {}
    }
  }
  const ready = (): boolean => {
    switch (proposal.action_key) {
      case 'inventory.shelf_recount':
        return state.decision === 'recount' ? !!state.seen : !!state.verified
      case 'scheduling.reassign_booking':
        return !!state.staff
      case 'inventory.reorder_review':
        return !!state.supplier && !!state.quantity
      default:
        return true
    }
  }
  return { state, set, build, ready, suppliers, staff }
}

/** Carries out ONE approved proposal. The server acts as the caller, once, and refuses anything that has changed. */
export function ProposalExecutor({ proposal, org, onDone }: { proposal: Proposal; org: string; onDone?: () => void }) {
  const { t } = useTranslation()
  const params = useParameters(proposal, org)
  const action = useAction()
  const candidates = new Set((proposal.payload.candidate_staff_ids as string[] | undefined) ?? [])
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void action.run(() => executeProposal(org, proposal.id, params.build())).then((ok) => ok && onDone?.())
  }
  const { state, set } = params
  const key = proposal.action_key
  return (
    <form
      onSubmit={submit}
      className="space-y-3 rounded-xl bg-muted/40 p-3"
      aria-label={t('demo.approvals.executeTitle')}
    >
      <p className="text-sm font-medium">{t('demo.approvals.executeTitle')}</p>
      <p className="text-xs text-muted-foreground">{t('demo.approvals.executeHelp')}</p>
      {key === 'inventory.shelf_recount' ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <SelectField
            label={t('demo.approvals.decision')}
            value={state.decision}
            onChange={(e) => set('decision', e.target.value)}
          >
            <option value="adjust">{t('demo.approvals.adjust')}</option>
            <option value="recount">{t('demo.approvals.recount')}</option>
          </SelectField>
          <FormField
            label={t('demo.approvals.seen')}
            type="number"
            min={0}
            value={state.seen ?? ''}
            onChange={(e) => set('seen', e.target.value)}
          />
          {state.decision === 'adjust' ? (
            <FormField
              label={t('demo.approvals.verifiedQuantity')}
              inputMode="decimal"
              value={state.verified ?? ''}
              onChange={(e) => set('verified', e.target.value)}
              required
            />
          ) : null}
        </div>
      ) : null}
      {key === 'scheduling.reassign_booking' ? (
        <SelectField
          label={t('demo.approvals.stylist')}
          value={state.staff ?? ''}
          onChange={(e) => set('staff', e.target.value)}
          required
        >
          <option value="">{t('demo.approvals.chooseStylist')}</option>
          {params.staff.data?.items
            .filter((s) => candidates.has(s.id))
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.full_name}
              </option>
            ))}
        </SelectField>
      ) : null}
      {key === 'inventory.reorder_review' ? (
        <div className="grid gap-3 sm:grid-cols-4">
          <SelectField
            label={t('demo.approvals.supplier')}
            value={state.supplier ?? ''}
            onChange={(e) => set('supplier', e.target.value)}
            required
          >
            <option value="">—</option>
            {params.suppliers.data?.items.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('demo.approvals.quantity')}
            inputMode="decimal"
            value={state.quantity ?? ''}
            onChange={(e) => set('quantity', e.target.value)}
            required
          />
          <SelectField
            label={t('demo.approvals.unit')}
            value={state.unit}
            onChange={(e) => set('unit', e.target.value)}
          >
            {UNITS.map((u) => (
              <option key={u} value={u}>
                {u}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('demo.approvals.unitCost')}
            inputMode="decimal"
            value={state.cost ?? ''}
            onChange={(e) => set('cost', e.target.value)}
          />
        </div>
      ) : null}
      {key !== 'inventory.shelf_recount' &&
      key !== 'scheduling.reassign_booking' &&
      key !== 'inventory.reorder_review' ? (
        <p className="text-sm text-muted-foreground">{t('demo.approvals.noInputs')}</p>
      ) : null}
      <div className="flex items-center gap-3">
        <Button type="submit" size="sm" disabled={action.busy || action.done || !params.ready()}>
          {t('demo.approvals.execute')}
        </Button>
        {action.done ? <span role="status">{t('demo.approvals.executed')}</span> : null}
      </div>
      <FormError error={action.failure} />
    </form>
  )
}
