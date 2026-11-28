import { chromium } from '@playwright/test';

const BASE = 'http://127.0.0.1:5199';
const PHOTO = process.argv[2];

const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage();
page.on('console', (msg) => console.log('CONSOLE:', msg.type(), msg.text()));
page.on('pageerror', (err) => console.log('PAGEERROR:', err.message));
page.on('response', async (res) => {
  if (res.url().includes('/api/')) {
    if (res.status() >= 400 || res.url().toLowerCase().includes('shelf') || res.url().toLowerCase().includes('photo')) {
      let body = '';
      try { body = await res.text(); } catch {}
      console.log('API', res.request().method(), res.status(), res.url(), body.slice(0, 600));
    }
  }
});

await page.goto(`${BASE}/dev-login.html`, { waitUntil: 'networkidle' });
await page.locator('li.card', { hasText: 'Admin' }).first().locator('button').click();
await page.waitForURL(`${BASE}/**`);
await page.waitForLoadState('networkidle');
await page.waitForTimeout(1000);

// Pick a specific branch first - the upload control is branch-scoped and hidden under "All branches".
const branchSwitcher = page.getByRole('button', { name: /all branches/i });
if (await branchSwitcher.count() > 0) {
  await branchSwitcher.click();
  await page.waitForTimeout(300);
  const option = page.getByRole('menuitemradio', { name: /Demo Branch One/i }).first();
  if (await option.count() > 0) {
    await option.click();
  } else {
    console.log('NO BRANCH ONE MENU OPTION FOUND');
  }
  await page.waitForTimeout(500);
}

await page.goto(`${BASE}/shelf`, { waitUntil: 'networkidle' });
await page.waitForTimeout(800);
console.log('---SHELF PAGE TEXT---');
console.log((await page.locator('body').innerText()).slice(0, 1200));

const fileInput = page.locator('input[type="file"]');
if (await fileInput.count() === 0) {
  console.log('NO FILE INPUT FOUND');
} else {
  await fileInput.setInputFiles(PHOTO);
  await page.waitForTimeout(500);
  const uploadBtn = page.getByRole('button', { name: /upload/i });
  await uploadBtn.click();
  await page.waitForTimeout(3000);
  console.log('---AFTER UPLOAD TEXT---');
  console.log((await page.locator('body').innerText()).slice(0, 1500));
  await page.screenshot({ path: 'C:/Users/isdar/AppData/Local/Temp/claude/72818227005ba21d/ce3b4157-46d1-4b88-8b66-03c4198b69c9/scratchpad/vision-upload-result.png' });
}

await browser.close();
console.log('DONE');
