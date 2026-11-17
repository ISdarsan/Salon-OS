import { defineConfig } from '@playwright/test'

/**
 * Browser-level tests. They drive the real app in headless Chromium, but the API and the sign-in service are
 * stubbed inside the browser (see e2e/support.ts): they prove the browser workflow, NOT the backend. Backend
 * behaviour is covered by the pytest suite.
 *
 * Run: npm run test:e2e   (first time: npx playwright install chromium)
 */
export const E2E_PORT = 5199

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: false,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${E2E_PORT}`,
    headless: true,
    trace: 'off',
  },
  webServer: {
    // the production bundle, built into its own folder so the normal dist/ is untouched
    command: `npx vite build --outDir dist-e2e --emptyOutDir && npx vite preview --outDir dist-e2e --port ${E2E_PORT} --strictPort --host 127.0.0.1`,
    url: `http://127.0.0.1:${E2E_PORT}`,
    reuseExistingServer: false,
    timeout: 180_000,
    env: {
      // Fake, non-secret values pointing at addresses the tests intercept. No real service is contacted.
      VITE_API_BASE_URL: 'http://127.0.0.1:8000',
      VITE_SUPABASE_URL: 'http://127.0.0.1:54321',
      VITE_SUPABASE_PUBLISHABLE_KEY: 'e2e-not-a-real-key',
    },
  },
})
