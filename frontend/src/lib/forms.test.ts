import { describe, expect, it } from 'vitest'
import { errorMessageKey } from '@/lib/errors'
import {
  collectErrors,
  validateEmail,
  validateNewPassword,
  validatePasswordRequired,
  validateRequired,
} from '@/lib/forms'
import { AuthError } from '@/features/auth/authClient'
import { ApiError } from '@/services/apiClient'

describe('form validators', () => {
  it('validates e-mail addresses', () => {
    expect(validateEmail('')).toEqual({ key: 'auth.validation.emailRequired' })
    expect(validateEmail('nope')).toEqual({ key: 'auth.validation.emailInvalid' })
    expect(validateEmail(' person@example.test ')).toBeNull()
  })

  it('validates passwords', () => {
    expect(validatePasswordRequired('')).not.toBeNull()
    expect(validateNewPassword('short')).toEqual({ key: 'auth.validation.passwordShort', values: { count: 8 } })
    expect(validateNewPassword('long enough password')).toBeNull()
  })

  it('collects only the failing fields', () => {
    const errors = collectErrors(
      { name: ' ', email: 'person@example.test' },
      { name: validateRequired('auth.validation.nameRequired'), email: validateEmail },
    )
    expect(Object.keys(errors)).toEqual(['name'])
  })
})

describe('errorMessageKey', () => {
  it('maps API and auth errors to translated messages, never to raw server text', () => {
    expect(errorMessageKey(new ApiError(0, 'network_error', 'x'))).toBe('errors.network')
    expect(errorMessageKey(new ApiError(401, 'token_expired', 'x'))).toBe('errors.sessionExpired')
    expect(errorMessageKey(new ApiError(403, 'forbidden', 'x'))).toBe('errors.forbidden')
    expect(errorMessageKey(new ApiError(404, 'not_found', 'x'))).toBe('errors.notFound')
    expect(errorMessageKey(new ApiError(409, 'conflict', 'x'))).toBe('errors.conflict')
    expect(errorMessageKey(new ApiError(422, 'validation_error', 'x'))).toBe('errors.validation')
    expect(errorMessageKey(new ApiError(500, 'internal_error', 'secret stack trace'))).toBe('errors.server')
    expect(errorMessageKey(new AuthError('invalid_credentials'))).toBe('auth.errors.invalidCredentials')
    expect(errorMessageKey(new Error('boom'))).toBe('errors.generic')
  })
})
