import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'
import i18n from '@/i18n'
import { resetApiConfig } from '@/services/apiClient'

beforeEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('en')
})

afterEach(() => {
  cleanup()
  resetApiConfig()
  vi.restoreAllMocks()
})
