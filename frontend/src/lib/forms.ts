import type { ParseKeys } from 'i18next'

/** Tiny form helpers: validators return a translation key (or null when valid). */

export const MIN_PASSWORD_LENGTH = 8

export type FieldError = { key: ParseKeys; values?: Record<string, unknown> } | null

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function validateEmail(value: string): FieldError {
  const trimmed = value.trim()
  if (!trimmed) return { key: 'auth.validation.emailRequired' }
  if (!EMAIL_PATTERN.test(trimmed)) return { key: 'auth.validation.emailInvalid' }
  return null
}

export function validatePasswordRequired(value: string): FieldError {
  return value ? null : { key: 'auth.validation.passwordRequired' }
}

export function validateNewPassword(value: string): FieldError {
  if (!value) return { key: 'auth.validation.passwordRequired' }
  if (value.length < MIN_PASSWORD_LENGTH) {
    return { key: 'auth.validation.passwordShort', values: { count: MIN_PASSWORD_LENGTH } }
  }
  return null
}

export function validateRequired(key: ParseKeys) {
  return (value: string): FieldError => (value.trim() ? null : { key })
}

/** Run validators and return only the failures, keyed by field name. */
export function collectErrors<T extends Record<string, string>>(
  values: T,
  validators: { [K in keyof T]?: (value: string) => FieldError },
): Partial<Record<keyof T, NonNullable<FieldError>>> {
  const errors: Partial<Record<keyof T, NonNullable<FieldError>>> = {}
  for (const name of Object.keys(validators) as (keyof T)[]) {
    const error = validators[name]?.(values[name] as string)
    if (error) errors[name] = error
  }
  return errors
}
