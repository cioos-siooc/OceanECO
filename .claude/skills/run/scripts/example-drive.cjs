// Representative smoke-drive: load the app, select the first station in the
// left panel, screenshot. Adapt for the interaction under test.
//
// Run:
//   source .claude/skills/run/scripts/resolve-playwright.sh
//   node .claude/skills/run/scripts/example-drive.cjs
const { chromium } = require('playwright');

const BASE_URL = process.env.APP_URL || 'http://localhost:9010';
const SHOT_DIR = process.env.SHOT_DIR || '.';

(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const consoleErrors = [];
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
  page.on('pageerror', (err) => consoleErrors.push('pageerror: ' + err.message));

  await page.goto(BASE_URL, { waitUntil: 'networkidle', timeout: 60000 });

  // Rows of the left panel's list (sensorInfo.vue); the selected one expands.
  const row = page.locator('.sensors__list .srow').first();
  await row.waitFor({ timeout: 30000 });
  await row.click();
  await page.locator('.srow--on .srow__detail').waitFor({ timeout: 10000 });
  console.log('selected:', await page.locator('.srow--on .srow__name').innerText());

  await page.screenshot({ path: `${SHOT_DIR}/drive.png` });
  console.log('console errors:', consoleErrors.length ? consoleErrors : 'none');

  await browser.close();
})().catch((err) => {
  console.error('ERROR', err);
  process.exit(1);
});
