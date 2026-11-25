import { useState } from 'react'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import type { JsonSchema, JsonSchemaProperty } from '@/types/agents'
import { humanize } from './parts'
import { useAgt, type AgtKey } from './useAgt'

type Values = Record<string, string | boolean>
type Errors = Record<string, { key: AgtKey; values?: Record<string, number> }>

const isDate = (p: JsonSchemaProperty) => p.format === 'date' || p.anyOf?.some((a) => a.format === 'date')
/** The allowed values of a choice field. An optional choice arrives as `anyOf: [{enum}, {type: null}]`. */
const enumOf = (p: JsonSchemaProperty): string[] | undefined => p.enum ?? p.anyOf?.find((a) => a.enum)?.enum
const kindOf = (p: JsonSchemaProperty) =>
  enumOf(p) ? 'enum' : p.type === 'boolean' ? 'boolean' : p.type === 'integer' ? 'integer' : isDate(p) ? 'date' : 'text'

/** Starting values: the schema's own defaults, shown so a person sees what will be used. */
export function initialValues(schema: JsonSchema | null): Values {
  const out: Values = {}
  for (const [name, p] of Object.entries(schema?.properties ?? {})) {
    out[name] =
      kindOf(p) === 'boolean'
        ? p.default === true
        : p.default === undefined || p.default === null
          ? ''
          : String(p.default)
  }
  return out
}

/**
 * Turn the form into the run input, or the errors to show. This is a convenience check: the server validates the same
 * schema again (a run with an invalid input is refused with a 422 and never created).
 */
export function buildInput(
  schema: JsonSchema | null,
  values: Values,
): { input: Record<string, unknown>; errors: Errors } {
  const input: Record<string, unknown> = {}
  const errors: Errors = {}
  for (const [name, p] of Object.entries(schema?.properties ?? {})) {
    const raw = values[name]
    const kind = kindOf(p)
    const required = schema?.required?.includes(name) ?? false
    if (kind === 'boolean') {
      input[name] = raw === true
      continue
    }
    const value = typeof raw === 'string' ? raw.trim() : ''
    if (value === '') {
      if (required) errors[name] = { key: 'agents.run.invalid' }
      continue
    }
    if (kind === 'integer') {
      const n = Number(value)
      if (!Number.isInteger(n)) {
        errors[name] = { key: 'agents.run.mustBeNumber' }
      } else if ((p.minimum !== undefined && n < p.minimum) || (p.maximum !== undefined && n > p.maximum)) {
        errors[name] = { key: 'agents.run.outOfRange', values: { min: p.minimum ?? 0, max: p.maximum ?? 0 } }
      } else {
        input[name] = n
      }
    } else if (kind === 'date') {
      if (Number.isNaN(Date.parse(value))) errors[name] = { key: 'agents.run.mustBeDate' }
      else input[name] = value
    } else if (kind === 'enum') {
      input[name] = value
    } else {
      input[name] = value
    }
  }
  // An agent that takes either a preset goal or a free-text request (the orchestrator) needs one of them.
  const props = schema?.properties ?? {}
  if ('goal' in props && 'request' in props && input.goal === undefined && input.request === undefined) {
    errors.request = { key: 'agents.run.goalOrRequest' }
  }
  return { input, errors }
}

/** The input fields of one agent, drawn from its declared JSON schema. Nothing about identity, role or branch is asked for. */
export function AgentInputForm({
  schema,
  values,
  errors,
  onChange,
}: {
  schema: JsonSchema | null
  values: Values
  errors: Errors
  onChange: (next: Values) => void
}) {
  const { t } = useAgt()
  const entries = Object.entries(schema?.properties ?? {})
  if (entries.length === 0) return <p className="text-sm text-muted-foreground">{t('agents.run.none')}</p>
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {entries.map(([name, p]) => {
        const kind = kindOf(p)
        const label = p.title ?? humanize(name)
        const error = errors[name] ? { key: errors[name].key as never, values: errors[name].values } : undefined
        const set = (v: string | boolean) => onChange({ ...values, [name]: v })
        if (kind === 'boolean') {
          return (
            <CheckField
              key={name}
              label={label}
              checked={values[name] === true}
              onChange={(e) => set(e.target.checked)}
            />
          )
        }
        if (kind === 'enum') {
          const optional = !(schema?.required?.includes(name) ?? false)
          return (
            <SelectField
              key={name}
              label={label}
              value={String(values[name] ?? '')}
              onChange={(e) => set(e.target.value)}
              {...(error ? { error } : {})}
            >
              {optional ? <option value="">{'—'}</option> : null}
              {(enumOf(p) ?? []).map((option) => (
                <option key={option} value={option}>
                  {humanize(option)}
                </option>
              ))}
            </SelectField>
          )
        }
        return (
          <FormField
            key={name}
            label={label}
            type={kind === 'date' ? 'date' : 'text'}
            inputMode={kind === 'integer' ? 'numeric' : undefined}
            value={String(values[name] ?? '')}
            onChange={(e) => set(e.target.value)}
            {...(error ? { error } : {})}
          />
        )
      })}
    </div>
  )
}

export function useInputForm(schema: JsonSchema | null) {
  const [values, setValues] = useState<Values>(() => initialValues(schema))
  const [errors, setErrors] = useState<Errors>({})
  return {
    values,
    errors,
    setValues,
    reset: (next: JsonSchema | null) => {
      setValues(initialValues(next))
      setErrors({})
    },
    validate: () => {
      const built = buildInput(schema, values)
      setErrors(built.errors)
      return Object.keys(built.errors).length === 0 ? built.input : null
    },
  }
}
