import { render, screen } from '@testing-library/react'
import { act } from 'react'
import { useTranslation } from 'react-i18next'
import { describe, expect, it } from 'vitest'
import i18n, { getStoredLanguage, isSupportedLanguage, setLanguage } from '@/i18n'
import { en } from '@/i18n/locales/en'
import { ml } from '@/i18n/locales/ml'
import { formatCurrency, formatDate, formatNumber, localeFor } from '@/lib/format'

function Sample() {
  const { t } = useTranslation()
  return (
    <div>
      <p>{t('nav.branches')}</p>
      <p>{t('auth.fullName')}</p>
    </div>
  )
}

describe('localization', () => {
  it('starts in English and renders from the central translation file', () => {
    render(<Sample />)
    expect(screen.getByText(en.nav.branches)).toBeInTheDocument()
  })

  it('switches language at runtime, updates <html lang>, and persists the choice', async () => {
    render(<Sample />)
    await act(() => setLanguage('ml'))
    expect(screen.getByText(ml.nav?.branches ?? '')).toBeInTheDocument()
    expect(document.documentElement.lang).toBe('ml')
    expect(getStoredLanguage()).toBe('ml')
  })

  it('falls back to English for strings not yet translated', async () => {
    render(<Sample />)
    await act(() => setLanguage('ml'))
    expect(ml.auth?.fullName).toBeUndefined()
    expect(screen.getByText(en.auth.fullName)).toBeInTheDocument()
  })

  it('renders Malayalam script (Unicode) intact', async () => {
    await setLanguage('ml')
    expect(i18n.t('branchSwitcher.allBranches')).toBe('എല്ലാ ശാഖകളും')
    expect(Array.from(i18n.t('common.signOut')).length).toBeGreaterThan(3)
  })

  it('ignores unsupported stored languages', () => {
    window.localStorage.setItem('salonos.language', 'xx')
    expect(getStoredLanguage()).toBe('en')
    expect(isSupportedLanguage('ml')).toBe(true)
    expect(isSupportedLanguage('fr')).toBe(false)
  })

  it('interpolates values', () => {
    expect(i18n.t('portal.title', { role: 'Owner' })).toBe('Owner workspace')
  })

  it('formats dates, numbers and currency by locale', () => {
    expect(localeFor('en')).toBe('en-IN')
    expect(localeFor('ml')).toBe('ml-IN')
    expect(localeFor('zz')).toBe('en-IN')
    const date = new Date(Date.UTC(2026, 10, 16, 12))
    expect(formatDate(date, 'en', { dateStyle: 'long', timeZone: 'UTC' })).toContain('November')
    expect(formatDate(date, 'ml', { dateStyle: 'long', timeZone: 'UTC' })).not.toContain('November')
    expect(formatNumber(1234567.5, 'en')).toBe('12,34,567.5') // Indian digit grouping
    expect(formatCurrency(1500, 'en')).toContain('1,500')
  })

  it('every Malayalam key exists in the English source (no orphan translations)', () => {
    const flatten = (object: object, prefix = ''): string[] =>
      Object.entries(object).flatMap(([key, value]) =>
        typeof value === 'object' && value !== null ? flatten(value, `${prefix}${key}.`) : [`${prefix}${key}`],
      )
    const english = new Set(flatten(en))
    for (const key of flatten(ml)) expect(english.has(key), key).toBe(true)
  })
})
