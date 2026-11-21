import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test, type Page} from '@playwright/test';

const output = resolve('../../.cache/browser-captures/forecast-panel/2026-11-18');
const retained = '00000000-0000-4000-8000-000000000999';
async function ready(page: Page) { await expect(page.getByRole('button', {name: /^Add .+ to basket$/})).toBeEnabled(); }
async function fit(page: Page) { expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); }
async function noPrediction(page: Page) {
  await expect(page.locator('#price-forecast')).not.toContainText(/RM\s*\d|\d+\.\d{2}/);
  await expect(page.locator('#price-forecast svg,#price-forecast canvas,#price-forecast img')).toHaveCount(0);
}
test.beforeEach(async ({request}) => { await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'normal'}}); });

test('closed evaluation names the exact item/unit and district after recorded stores and history', async ({page}) => {
  await page.goto('/items/1'); await ready(page);
  const panel = page.locator('#price-forecast');
  await expect(panel.getByRole('heading', {name: 'Forecast evaluation in progress'})).toBeVisible();
  await expect(panel).toContainText('AYAM BERSIH - STANDARD'); await expect(panel).toContainText('Quoted unit: 1kg');
  await expect(panel).toContainText('Johor Bahru, 12 Nov 2026');
  const positions = await page.locator('#price-history,#price-forecast,#store-prices').evaluateAll(nodes => nodes.map(node => node.id));
  expect(positions).toEqual(['store-prices', 'price-history', 'price-forecast']); await noPrediction(page);
  await panel.getByText('How forecast evaluation works', {exact: true}).focus(); await page.keyboard.press('Enter');
  await expect(panel).toContainText('fixed set of stores'); await expect(panel).toContainText('1–6 days ahead');
  await expect(panel).toContainText('calibration'); await expect(page.locator('.hero-price')).toContainText('6.79');
});

test('forecast failures and invalid payloads are isolated, with working same-context retry', async ({page, request}) => {
  for (const mode of ['forecast-error', 'forecast-invalid-identity', 'forecast-unexpected-values']) {
    await request.post('http://127.0.0.1:18181/test-state', {data: {mode}});
    await page.goto('/items/1?district=pilot-district-2&days=7&as_of=2026-11-12'); await ready(page);
    await expect(page.locator('#price-forecast')).toContainText('Forecast status unavailable');
    await expect(page.locator('.hero-price')).toBeVisible(); await expect(page.locator('.price-chart svg')).toBeVisible();
    await expect(page.getByTestId('store-price-row').first()).toBeVisible(); await noPrediction(page);
  }
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'normal'}});
  await page.getByRole('link', {name: 'Retry forecast status', exact: true}).click(); await ready(page);
  await expect(page.locator('#price-forecast')).toContainText('Forecast evaluation in progress');
  await expect(page.locator('#price-forecast')).toContainText('Kinta, 12 Nov 2026');
  expect(new URL(page.url()).searchParams.get('days')).toBe('7');
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'forecast-observed-error'}});
  await page.goto('/items/47'); await ready(page);
  await expect(page.getByRole('heading', {name: 'IKAN CENCARU (ANTARA 4 HINGGA 6 EKOR SEKILOGRAM)', exact: true})).toBeVisible();
  await expect(page.locator('.unit-tag')).toHaveText('1kg');
  await expect(page.locator('#price-forecast')).toContainText('Forecast evaluation in progress');
  await expect(page.locator('.hero-price')).toHaveCount(0);
});

test('historical and retained-release states are specific and historical reason takes precedence', async ({page, request}) => {
  await page.goto('/items/1?as_of=2026-11-11'); await ready(page);
  await expect(page.locator('#price-forecast')).toContainText('Forecast unavailable for this date');
  await expect(page.locator('#price-forecast')).toContainText('not reconstructed for historical comparisons'); await noPrediction(page);
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'forecast-old-release'}});
  await page.goto(`/items/1?release_id=${retained}`); await ready(page);
  await expect(page.locator('#price-forecast')).toContainText('Forecast unavailable for this release');
  await expect(page.locator('.hero-price')).toBeVisible();
  await page.goto(`/items/1?release_id=${retained}&as_of=2026-11-11`); await ready(page);
  await expect(page.locator('#price-forecast')).toContainText('Forecast unavailable for this date'); await noPrediction(page);
});

test('context-changing navigation hides the old forecast context while the independent request loads', async ({page, request}) => {
  await page.goto('/items/1'); await ready(page);
  await expect(page.locator('#price-forecast')).toContainText('Johor Bahru');
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'forecast-slow'}});
  await page.getByText('Comparison settings', {exact: true}).click();
  await page.getByLabel('Compare in', {exact: true}).selectOption('pilot-district-2');
  await page.getByRole('button', {name: 'Update comparison', exact: true}).click();
  await expect(page.locator('#price-forecast')).toContainText('Updating forecast status for your comparison…');
  await expect(page.locator('#price-forecast')).not.toContainText('Johor Bahru');
  await expect(page.locator('#price-forecast')).toContainText('Kinta'); await noPrediction(page);
});

test('phone panel keeps long identities, missing images, stale/empty observations and forecast errors readable', async ({browser, request}) => {
  mkdirSync(output, {recursive: true});
  const context = await browser.newContext({hasTouch: true, isMobile: true, viewport: {width: 320, height: 844}});
  const page = await context.newPage(); const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  await page.route('**/media/items/**/*.webp', route => route.abort('failed'));
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({width, height: 844}); await page.goto('/items/47'); await ready(page); await fit(page);
    const panel = page.locator('#price-forecast'); await panel.scrollIntoViewIfNeeded(); await noPrediction(page);
    await expect(panel).toContainText('IKAN CENCARU (ANTARA 4 HINGGA 6 EKOR SEKILOGRAM)');
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-panel.png`)});
    const summary = panel.locator('summary'); const box = await summary.boundingBox(); expect(box!.height).toBeGreaterThanOrEqual(44);
    await summary.tap(); await fit(page);
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-methodology.png`)});
  }
  for (const mode of ['stale', 'empty', 'forecast-error']) {
    await request.post('http://127.0.0.1:18181/test-state', {data: {mode}});
    await page.setViewportSize({width: 320, height: 844}); await page.goto('/items/47'); await ready(page);
    await page.locator('#price-forecast').scrollIntoViewIfNeeded(); await fit(page); await noPrediction(page);
    await page.screenshot({path: resolve(output, `fixture-320-${mode}.png`)});
    await expect(page.locator('#price-forecast')).toContainText(mode === 'forecast-error' ? 'Forecast status unavailable' : 'Forecast evaluation in progress');
  }
  for (const viewport of [{width: 844, height: 390}, {width: 1440, height: 1000}]) { await page.setViewportSize(viewport); await fit(page); }
  await page.screenshot({path: resolve(output, 'fixture-desktop-error.png')});
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'normal'}});
  await page.goto('/items/47'); await ready(page); await page.locator('#price-forecast').scrollIntoViewIfNeeded();
  await page.screenshot({path: resolve(output, 'fixture-desktop-panel.png')});
  await page.setViewportSize({width: 780, height: 1000}); await page.evaluate(() => {document.documentElement.style.zoom = '2';}); await fit(page);
  await page.evaluate(() => {document.documentElement.style.zoom = '';});
  await page.locator('#price-forecast summary').focus(); await page.keyboard.press('Enter'); await fit(page);
  expect(errors).toEqual([]); await context.close();
});
