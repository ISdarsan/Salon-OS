import { defineConfig, devices } from '@playwright/test'

/**
 * Walkthrough of the LOCAL DEMO STACK (`scripts/dev.ps1 start`) in a real browser: every role, the public pages, the five scenarios and the
 * attempts a person should be refused. Local only (127.0.0.1); synthetic data only. Run after the stack prints READY:
 *   cd frontend; npx playwright test -c playwright.dev.config.ts
 */
export default defineConfig({
  testDir: './e2e-dev',
  timeout: 15 * 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  outputDir: process.env.DEV_OUT ?? './test-results-dev',
  use: { baseURL: 'http://127.0.0.1:5199', trace: 'off', screenshot: 'off', ...devices['Desktop Chrome'] },
})
