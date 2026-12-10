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
test('source dates and model support/MAE/MASE tradeoff are labelled and stay distinct from public forecasts', async ({page}) => {
  await page.goto('/about-data'); await ready(page);
  await expect(page.locator('.methodology-facts').first()).toContainText(formatDate(addDays(malaysiaToday(), -1), true));
  await expect(page.locator('.methodology-facts').first()).toContainText(formatDate(malaysiaToday(), true));
  await expect(page.locator('.methodology-source-note')).toContainText('does not mean a new observation');
  await page.getByRole('navigation', {name: 'On this page'}).getByRole('link', {name: 'Comparisons'}).focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#comparison-heading$/);
  await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeInViewport();
  const evaluation = page.locator('#model-performance');
  await expect(evaluation).toContainText('Persistence remains recommended'); await expect(evaluation).toContainText('2 common scored targets out of 8 archived tasks per method in this report');
  await expect(evaluation).toContainText('4 outcomes for these tasks have not elapsed'); await expect(evaluation).toContainText('2 elapsed tasks have no observed outcome');
  await expect(evaluation.locator('.performance-methods').first()).toContainText('RM 0.2');
  await expect(evaluation.locator('.performance-methods').first()).toContainText('RM 0.25');
  await expect(evaluation.locator('.performance-methods').first()).toContainText('1.2'); await expect(evaluation.locator('.performance-methods').first()).toContainText('scaled error; unitless');
  await expect(evaluation.locator('.performance-relative').first()).toContainText('20.00% lower MAE');
  await expect(evaluation).toContainText('Public price forecasts are not approved');
  await page.getByText('Breakdown by days ahead', {exact: false}).click();
  await expect(evaluation).toContainText('1 day ahead at issuance'); await expect(evaluation).toContainText('2 days ahead at issuance');
  await expect(evaluation.locator('.performance-breakdown').last()).toContainText('Not supported');
});
test('source outage and evaluation error/unpublished/invalid states remain independently usable with retry', async ({page, request}) => {
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology-source-error'}});
  await page.goto('/about-data'); await ready(page);
  await expect(page.getByRole('heading', {name: 'Source data is temporarily unavailable'})).toBeVisible();
  await expect(page.locator('#model-performance')).toContainText('Persistence remains recommended');
  await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeVisible();
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology-performance-error'}});
  await page.goto('/about-data'); await ready(page);
  await expect(page.locator('#model-performance')).toContainText('Evaluation results are temporarily unavailable');
  await expect(page.locator('.methodology-facts').first()).toContainText('Latest source observation');
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology'}});
  await page.getByRole('button', {name: 'Retry evaluation results'}).click(); await expect(page.locator('#model-performance')).toContainText('Persistence remains recommended');
  for (const mode of ['methodology-unpublished', 'methodology-invalid']) {
    await request.post('http://127.0.0.1:18181/test-state', {data: {mode}}); await page.goto('/about-data');
    await expect(page.locator('#model-performance')).toContainText(mode === 'methodology-unpublished' ? 'No evaluation report published' : 'Evaluation results are temporarily unavailable');
    await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeVisible();
  }
});
test('source filters update exact pinned coverage while unfiltered evaluation remains explicitly labelled', async ({page}) => {
  await page.goto('/about-data'); await ready(page);
  await page.getByLabel('Coverage area').selectOption('pilot-district-2'); await page.getByRole('button', {name: 'Update coverage'}).click();
  await expect(page).toHaveURL(/district=pilot-district-2/); await expect(page.getByRole('heading', {name: 'Kinta', exact: true})).toBeVisible();
  await expect(page.locator('#model-performance')).toContainText('all evaluated items and districts');
  await expect(page.locator('#model-performance')).toContainText('2 common scored targets out of 8 archived tasks per method in this report');
});
test('mobile methodology handles long identities, unknown metrics, stale source and errors with touch and reflow', async ({browser, request}) => {
  mkdirSync(output, {recursive: true});
  const context = await browser.newContext({hasTouch: true, isMobile: true, viewport: {width: 320, height: 844}});
  const page = await context.newPage(); const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({width, height: 844}); await page.goto('/about-data'); await ready(page); await fit(page);
    for (const link of await page.locator('.basket-navigation a').all()) { const box = await link.boundingBox(); expect(box!.height).toBeGreaterThanOrEqual(44); }
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-source.png`)});
    await page.locator('.methodology-facts').first().evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'}));
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-source-dates.png`)});
    await page.locator('#model-performance').evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'})); await fit(page);
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-performance.png`)});
    await page.locator('#model-performance > .methodology-subheading').evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'}));
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-metrics.png`)});
    await page.getByText('Breakdown by exact item', {exact: false}).tap();
    await page.locator('.performance-breakdown li').last().evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'})); await fit(page);
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(output, `fixture-${width}-unknown-item.png`)});
  }
  for (const mode of ['methodology-stale', 'methodology-unpublished', 'methodology-performance-error', 'methodology-source-error', 'methodology-zero-baseline']) {
    await request.post('http://127.0.0.1:18181/test-state', {data: {mode}}); await page.goto('/about-data'); await ready(page); await fit(page);
    await page.locator('#model-performance').scrollIntoViewIfNeeded();
    await page.screenshot({path: resolve(output, `fixture-430-${mode}.png`)});
    if (mode === 'methodology-zero-baseline') await expect(page.locator('.performance-relative').first()).toContainText('not defined');
    if (mode === 'methodology-stale') await expect(page.getByText('Stale prices do not enter current comparisons.', {exact: false})).toBeVisible();
  }
  for (const viewport of [{width: 844, height: 390}, {width: 1440, height: 1000}]) { await page.setViewportSize(viewport); await fit(page); }
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'methodology'}}); await page.goto('/about-data'); await ready(page);
  await page.locator('#model-performance').evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'}));
  await page.screenshot({path: resolve(output, 'fixture-desktop.png')});
  await page.setViewportSize({width: 780, height: 1000}); await page.evaluate(() => {document.documentElement.style.zoom = '2';}); await fit(page);
  await page.evaluate(() => {document.documentElement.style.zoom = '';});
  await page.getByText('How to read MAE, MASE and support', {exact: true}).focus(); await page.keyboard.press('Enter');
  await expect(page.locator('#model-performance')).toContainText('Raw prediction-row volume');
  expect(errors).toEqual([]); await context.close();
});
test('static definitions and attribution remain available without JavaScript or services', async ({browser, request}) => {
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'outage'}});
  const context = await browser.newContext({javaScriptEnabled: false}); const page = await context.newPage(); await page.goto('/about-data');
  await expect(page.getByRole('heading', {name: 'How comparisons work'})).toBeVisible();
  await expect(page.getByRole('link', {name: /Official PriceCatcher data/})).toBeVisible(); await context.close();
});
