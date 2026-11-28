// Opens a visible browser signed in as a synthetic person of the LOCAL preview stack (never a real account).
// usage: node scripts/preview_open.cjs <state.json> [person] [path]
const { createRequire } = require('module')
const path = require('path')
const fs = require('fs')

const req = createRequire(path.join(__dirname, '..', 'frontend', 'package.json'))
const { chromium } = req('@playwright/test')

const [statePath, who = 'owner', start = '/owner'] = process.argv.slice(2)
if (!statePath) {
  console.log('usage: node scripts/preview_open.cjs <state.json> [person] [path]')
  process.exit(1)
}
const state = JSON.parse(fs.readFileSync(statePath, 'utf8'))
const person = state.people[who]
if (!person) {
  console.log('unknown person; choose from', Object.keys(state.people).join(', '))
  process.exit(1)
}

;(async () => {
  const browser = await chromium.launch({ headless: false })
  const context = await browser.newContext({ baseURL: state.web, viewport: null })
  const session = {
    access_token: person.token,
    refresh_token: 'live-test-refresh',
    token_type: 'bearer',
    expires_in: 43000,
    expires_at: Math.floor(Date.now() / 1000) + 43000,
    user: {
      id: person.auth_user_id,
      aud: 'authenticated',
      role: 'authenticated',
      email: person.email,
      app_metadata: {},
      user_metadata: { full_name: who },
      created_at: '2026-01-01T00:00:00Z',
    },
  }
  await context.addInitScript((value) => window.localStorage.setItem('sb-127-auth-token', JSON.stringify(value)), session)
  const page = await context.newPage()
  await page.goto(start)
  console.log('opened', state.web + start, 'as', who)
  await new Promise((resolve) => browser.on('disconnected', resolve))
})()
