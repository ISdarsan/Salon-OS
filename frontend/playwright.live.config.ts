import { defineConfig, devices } from '@playwright/test'
import { readFileSync } from 'node:fs'

/**
 * Browser acceptance tests against the REAL local stack (production frontend bundle + FastAPI + PostgreSQL with
 * row-level security). Nothing is stubbed. Start the stack first:
 *   backend\.venv\Scripts\python.exe scripts\live_stack.py --state <state.json>
 * then:  $env:LIVE_STATE='<state.json>'; npx playwright test -c playwright.live.config.ts
 *
 * The only stand-in is the identity provider (a local JWKS server + throw-away signing key; see
 * scripts/live_stack.py). No hosted service is contacted.
 */
const statePath = process.env.LIVE_STATE
if (!statePath) throw new Error('Set LIVE_STATE to the state file written by scripts/live_stack.py')
const state = JSON.parse(readFileSync(statePath, 'utf8')) as { web: string }

export default defineConfig({
  testDir: './e2e-live',
  timeout: 90_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  outputDir: process.env.LIVE_OUT ?? './test-results-live',
  use: { baseURL: state.web, trace: 'off', screenshot: 'off' },
  projects: [
    // The data-changing workflow runs once, on a desktop viewport.
    {
      name: 'desktop',
      testMatch:
        /flow\.spec\.ts|layout\.spec\.ts|access\.spec\.ts|finance\.spec\.ts|feedback\.spec\.ts|reports\.spec\.ts|public\.spec\.ts|roles\.spec\.ts/,
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } },
    },
    // The same screens on a phone-sized viewport. Run it after the desktop project so the data exists
    // (`--project=desktop --project=mobile`; projects run in order with one worker).
    {
      name: 'mobile',
      testMatch: /layout\.spec\.ts|mobile\.spec\.ts|public-mobile\.spec\.ts/,
      use: { ...devices['Pixel 7'] },
    },
  ],
})
