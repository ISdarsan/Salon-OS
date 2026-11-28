import type { ParseKeys } from 'i18next'
import { AuthError } from '@/features/auth/authClient'
import { ApiError } from '@/services/apiClient'

/** Map any thrown error to a translated message key. Raw server messages are never shown to users. */
export function errorMessageKey(error: unknown): ParseKeys {
  if (error instanceof AuthError) {
    switch (error.code) {
      case 'invalid_credentials':
        return 'auth.errors.invalidCredentials'
      case 'email_not_confirmed':
        return 'auth.errors.emailNotConfirmed'
      case 'user_exists':
        return 'auth.errors.userExists'
      case 'weak_password':
        return 'auth.errors.weakPassword'
      case 'rate_limited':
        return 'auth.errors.rateLimited'
      default:
        return 'auth.errors.generic'
    }
  }
  if (error instanceof ApiError) {
    if (error.code === 'network_error') return 'errors.network'
    if (error.code === 'appointment_conflict') return 'errors.appointmentConflict'
    if (error.code === 'stylist_unavailable') return 'errors.stylistUnavailable'
    if (error.code === 'slot_unavailable') return 'errors.slotUnavailable'
    if (error.code === 'outside_business_hours') return 'errors.outsideBusinessHours'
    if (error.code === 'link_pending') return 'errors.linkPending'
    if (['token_expired', 'invalid_token', 'not_authenticated'].includes(error.code)) return 'errors.sessionExpired'
    if (error.status === 403) return 'errors.forbidden'
    if (error.status === 404) return 'errors.notFound'
    if (error.status === 409) return 'errors.conflict'
    if (error.status === 422) return 'errors.validation'
    if (error.status >= 500) return 'errors.server'
  }
  return 'errors.generic'
}

/**
 * The server's own wording for business-rule refusals (e.g. "A service cannot be activated while a variant has
 * no regular price."). These messages are authored by us and safe to show; every other error returns null so
 * internals are never displayed.
 */
export function errorDetail(error: unknown): string | null {
  if (
    error instanceof ApiError &&
    [
      'invalid_request',
      'conflict',
      'invalid_transition',
      'leave_overlap',
      'already_punched_in',
      'not_punched_in',
      // inventory refusals (authored by us: e.g. "tracks expiry: enter the batch expiry date")
      'stock_request_invalid',
      'invalid_unit_or_quantity',
      'no_approved_mapping',
      'consumption_already_confirmed',
      'import_file_invalid',
      'idempotency_key_reused',
    ].includes(error.code)
  ) {
    return error.message
  }
  return null
}
