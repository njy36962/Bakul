import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test, type Page} from '@playwright/test';
import {addDays, formatDate, malaysiaToday} from '../../src/lib/format.ts';

const output = resolve('../../.cache/browser-captures/methodology-web');
async function ready(page: Page) { await expect(page.locator('.basket-navigation')).toHaveAttribute('data-enhanced', 'true'); }
async function fit(page: Page) { expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); }
test.beforeEach(async ({request}) => { await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology'}}); });

test('shared navigation reaches methodology from browse, detail and basket without losing basket state', async ({page}) => {
  for (const url of ['/', '/items/1', '/basket']) {
    await page.goto(url); await ready(page); await page.getByRole('link', {name: 'About data', exact: true}).click();
    await expect(page.getByRole('heading', {name: 'Know what you’re comparing'})).toBeVisible();
    await expect(page.getByRole('link', {name: 'About data', exact: true})).toHaveAttribute('aria-current', 'page');
  }
});

test('source dates and comparison definitions are labelled and retired forecast sections stay absent', async ({page}) => {
  await page.goto('/about-data'); await ready(page);
  await expect(page.locator('.methodology-facts').first()).toContainText(formatDate(addDays(malaysiaToday(), -1), true));
  await expect(page.locator('.methodology-facts').first()).toContainText(formatDate(malaysiaToday(), true));
  await expect(page.locator('.methodology-source-note')).toContainText('does not mean a new observation');
  await expect(page.locator('#model-performance')).toHaveCount(0);
  await page.getByRole('navigation', {name: 'On this page'}).getByRole('link', {name: 'Comparisons'}).focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#comparison-heading$/);
  await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeInViewport();
  await expect(page.getByText('evaluated offline and retired', {exact: false})).toBeVisible();
  await page.goto('/items/1');
  await expect(page.locator('#price-forecast')).toHaveCount(0);
  await expect(page.locator('#price-history')).toBeVisible();
});

test('source outage keeps static definitions usable and supports retry', async ({page, request}) => {
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology-source-error'}});
  await page.goto('/about-data'); await ready(page);
  await expect(page.getByRole('heading', {name: 'Source data is temporarily unavailable'})).toBeVisible();
  await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeVisible();
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology'}});
  await page.getByRole('button', {name: 'Retry source data'}).click();
  await expect(page.locator('.methodology-facts').first()).toContainText('Latest source observation');
});

test('source filters update exact pinned coverage', async ({page}) => {
  await page.goto('/about-data'); await ready(page);
  await page.getByLabel('Coverage area').selectOption('pilot-district-2');
  await page.getByRole('button', {name: 'Update coverage'}).click();
  await expect(page).toHaveURL(/district=pilot-district-2/);
  await expect(page.getByRole('heading', {name: 'Kinta', exact: true})).toBeVisible();
});

test('mobile methodology handles stale source, errors, touch and reflow', async ({browser, request}) => {
  mkdirSync(output, {recursive: true});
  const context = await browser.newContext({hasTouch: true, isMobile: true, viewport: {width: 320, height: 844}});
  const page = await context.newPage(); const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({width, height: 844}); await page.goto('/about-data'); await ready(page); await fit(page);
    for (const link of await page.locator('.basket-navigation a').all()) { const box = await link.boundingBox(); expect(box!.height).toBeGreaterThanOrEqual(44); }
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-source.png`)});
  }
  for (const mode of ['methodology-stale', 'methodology-source-error']) {
    await request.post('http://127.0.0.1:18181/test-state', {data: {mode}}); await page.goto('/about-data'); await ready(page); await fit(page);
    if (mode === 'methodology-stale') await expect(page.getByText('Stale prices do not enter current comparisons.', {exact: false})).toBeVisible();
  }
  for (const viewport of [{width: 844, height: 390}, {width: 1440, height: 1000}]) { await page.setViewportSize(viewport); await fit(page); }
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology'}}); await page.goto('/about-data'); await ready(page);
  await page.screenshot({path: resolve(output, 'fixture-desktop.png')});
  await page.setViewportSize({width: 780, height: 1000}); await page.evaluate(() => {document.documentElement.style.zoom = '2';}); await fit(page);
  expect(errors).toEqual([]); await context.close();
});

test('static definitions and attribution remain available without JavaScript or services', async ({browser, request}) => {
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'outage'}});
  const context = await browser.newContext({javaScriptEnabled: false}); const page = await context.newPage(); await page.goto('/about-data');
  await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeVisible();
  await expect(page.getByRole('link', {name: /Official PriceCatcher data/})).toBeVisible(); await context.close();
});
