import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test, type Page} from '@playwright/test';

const saved = [{item_code: 1, item: 'AYAM BERSIH - STANDARD', unit: '1kg', quantity: '0.5'},
  {item_code: 1110, item: 'TELUR AYAM GRED B', unit: '30 biji', quantity: '1'}];
async function seed(page: Page) { await page.addInitScript(lines => localStorage.setItem('bakul.basket.v1', JSON.stringify({version: 1, lines})), saved); }
async function ready(page: Page) { await expect(page.locator('.basket-context-controls')).toHaveAttribute('data-enhanced', 'true'); }
const compareButton = (page: Page) => page.getByRole('button', {name: 'Compare recorded prices', exact: true});
async function compare(page: Page) { await expect(compareButton(page)).toBeEnabled(); await compareButton(page).click(); await expect(page.locator('.basket-results')).toBeVisible(); }
async function enable(page: Page) { await page.getByRole('checkbox', {name: 'Nearby stores Optional'}).check(); }
async function manual(page: Page) { await expect(page.getByLabel('Or choose a starting store')).toBeEnabled(); await page.getByLabel('Or choose a starting store').selectOption('1'); await expect(page.getByLabel('Or choose a starting store')).toHaveValue('1'); }
async function fit(page: Page) { expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true); }
test.beforeEach(async ({request}) => { await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby'}}); });

test('nearby is opt-in, limits comparisons before ranking, and keeps origin out of URLs and saved basket', async ({page}) => {
  await seed(page); const urls: string[] = []; page.on('request', request => urls.push(request.url()));
  await page.goto('/basket'); await ready(page);
  await expect(page.getByRole('checkbox', {name: 'Nearby stores Optional'})).not.toBeChecked();
  expect(urls.some(url => url.includes('/store-locations'))).toBe(false);
  const districtRequest = page.waitForRequest(request => request.url().endsWith('/basket/compare'));
  await compare(page); expect((await districtRequest).postDataJSON()).not.toHaveProperty('nearby');
  await enable(page); await expect(page.locator('.basket-results')).toHaveCount(0); await expect(compareButton(page)).toBeDisabled(); await manual(page);
  await page.getByRole('radio', {name: '3 km', exact: true}).check();
  const request = page.waitForRequest(request => request.url().endsWith('/basket/compare'));
  await compare(page); expect((await request).postDataJSON().nearby).toEqual({latitude: 1.5, longitude: 103.7, radius_km: 3});
  await expect(page.locator('.nearby-result-coverage')).toContainText('1 store within 3 km');
  await expect(page.locator('.basket-store')).toHaveCount(1); await expect(page.locator('.basket-store-distance')).toContainText('0.00 km');
  await page.locator('.basket-store summary').click();
  const maps = page.locator('.basket-store .store-directions').getByRole('link', {name: /Google Maps/});
  await expect(maps).toHaveAttribute('href', 'https://www.google.com/maps/dir/?api=1&destination=1.5,103.7');
  await page.getByRole('radio', {name: '5 km', exact: true}).check(); await compare(page);
  await expect(page.locator('.nearby-result-coverage')).toContainText('2 stores within 5 km');
  await expect(page.locator('.basket-store').first()).toContainText('RM 17.00');
  await page.getByRole('radio', {name: '10 km', exact: true}).check(); await compare(page);
  await expect(page.locator('.nearby-result-coverage')).toContainText('3 stores within 10 km');
  expect(urls.filter(url => url.includes('latitude=') || url.includes('longitude=') || url.includes('1.5%2C103.7'))).toEqual([]);
  expect(new URL(page.url()).search).not.toMatch(/latitude|longitude|nearby/);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('bakul.basket.v1')!))).toEqual({version: 1, lines: saved});
});

test('denied geolocation keeps reviewed-store fallback usable, with loading, error retry and empty coverage', async ({page, request}) => {
  await seed(page);
  await page.addInitScript(() => Object.defineProperty(navigator, 'geolocation', {value: {getCurrentPosition: (_success: unknown, fail: (error: {code: number}) => void) => fail({code: 1})}}));
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-locations-error'}});
  await page.goto('/basket'); await ready(page); await enable(page);
  await page.getByRole('button', {name: 'Use my location', exact: true}).click();
  await expect(page.getByText('Location access was denied. Choose a reviewed starting store instead.')).toBeVisible();
  await expect(page.getByRole('button', {name: 'Retry reviewed stores'})).toBeVisible();
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-locations-slow'}});
  await page.getByRole('button', {name: 'Retry reviewed stores'}).click();
  await expect(page.getByText('Loading reviewed starting stores…')).toBeVisible(); await manual(page); await compare(page);
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-no-locations'}});
  await page.reload(); await ready(page); await enable(page);
  await expect(page.locator('.nearby-coverage')).toContainText('0 of 3 stores in this area');
  await expect(page.getByLabel('Or choose a starting store')).toBeDisabled();
  await page.getByRole('checkbox', {name: 'Nearby stores Optional'}).uncheck(); await compare(page);
  await expect(page.locator('.nearby-result-coverage')).toHaveCount(0);
});

test('device location has no radius stores, partial prices stay separate, and historical directions stay unavailable', async ({page, context, request}) => {
  await context.grantPermissions(['geolocation']); await context.setGeolocation({latitude: 70, longitude: 70});
  await seed(page); await page.goto('/basket'); await ready(page); await enable(page);
  await page.getByRole('button', {name: 'Use my location', exact: true}).click(); await expect(page.getByText('Using your device location')).toBeVisible(); await compare(page);
  await expect(page.locator('.nearby-result-coverage')).toContainText('No stores are inside this radius');
  await expect(page.locator('.basket-store')).toHaveCount(0); await expect(page.locator('.basket-theory')).toContainText('total is unknown');
  await context.setGeolocation({latitude: 1.5, longitude: 103.7});
  await page.getByRole('button', {name: 'Use my location', exact: true}).click();
  await expect(page.getByText('Using your device location')).toBeVisible(); await compare(page);
  await expect(page.locator('.nearby-result-coverage')).toContainText('2 stores within 5 km');
  await manual(page);
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-partial'}}); await compare(page);
  await expect(page.locator('.basket-partial')).toHaveCount(2); await page.locator('.basket-partial summary').first().click();
  await expect(page.locator('.basket-partial .basket-missing li').first()).toBeVisible(); await fit(page);
  await page.locator('.basket-settings summary').click();
  const date = await page.getByLabel('Comparison date', {exact: true}).inputValue();
  const earlier = new Date(date + 'T00:00:00Z'); earlier.setUTCDate(earlier.getUTCDate() - 1);
  await page.getByLabel('Comparison date', {exact: true}).fill(earlier.toISOString().slice(0, 10));
  await expect(page).toHaveURL(new RegExp(`as_of=${earlier.toISOString().slice(0,10)}`)); await ready(page); await enable(page); await manual(page); await compare(page);
  await expect(page.locator('.nearby-result-coverage')).toContainText("Directions are available only for today's comparison");
  await page.locator('.basket-partial summary').first().click(); await expect(page.locator('.store-directions')).toHaveCount(0);
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-stale'}}); await page.goto('/basket'); await ready(page);
  await expect(page.getByText('Source observations are older than three days.')).toBeVisible(); await enable(page); await manual(page); await compare(page);
  await expect(page.locator('.basket-theory')).toContainText('total is unknown');
});

test('superseded radius responses and device callbacks cannot restore old comparisons or locations', async ({page, request}) => {
  await seed(page);
  await page.addInitScript(() => Object.defineProperty(navigator, 'geolocation', {value: {getCurrentPosition: (success: (position: unknown) => void) => {
    (window as unknown as {finishFixtureLocation: () => void}).finishFixtureLocation = () => success({coords: {latitude: 1.5, longitude: 103.7}});
  }}}));
  await page.goto('/basket'); await ready(page); await enable(page); await manual(page);
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-slow'}});
  const started = page.waitForRequest(request => request.url().endsWith('/basket/compare'));
  const cancelled = page.waitForEvent('requestfailed', request => request.url().endsWith('/basket/compare'));
  await compareButton(page).click(); await started;
  await page.getByRole('radio', {name: '3 km', exact: true}).check(); await cancelled;
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby'}});
  await expect(page.locator('.basket-results')).toHaveCount(0); await compare(page);
  await page.getByRole('button', {name: 'Use my location', exact: true}).click(); await manual(page);
  await page.evaluate(() => (window as unknown as {finishFixtureLocation: () => void}).finishFixtureLocation());
  await expect(page.getByText('Using your device location')).toHaveCount(0);
  await expect(page.locator('.nearby-selected')).toContainText('Starting from Reviewed Starting Store');
  await page.getByRole('button', {name: 'Use my location', exact: true}).click(); await expect(page.getByText('Finding your location…')).toBeVisible();
  await page.getByRole('checkbox', {name: 'Nearby stores Optional'}).uncheck();
  await page.evaluate(() => (window as unknown as {finishFixtureLocation: () => void}).finishFixtureLocation());
  await expect(page.getByText('Using your device location')).toHaveCount(0);
  await compare(page); await expect(page.locator('.nearby-result-coverage')).toHaveCount(0);
  await enable(page); await page.getByRole('button', {name: 'Use my location', exact: true}).click();
  await page.locator('.basket-settings summary').click();
  await page.getByLabel('Compare in', {exact: true}).selectOption('pilot-district-2');
  await page.evaluate(() => (window as unknown as {finishFixtureLocation: () => void}).finishFixtureLocation());
  await expect(page.getByRole('checkbox', {name: 'Nearby stores Optional'})).not.toBeChecked();
  await expect(page.getByText('Using your device location')).toHaveCount(0);
});

test('unsupported, unavailable and timed-out device location always leave the manual fallback available', async ({browser}) => {
  for (const kind of ['unsupported', 'unavailable', 'timeout']) {
    const page = await browser.newPage(); await seed(page);
    await page.addInitScript(kind => Object.defineProperty(navigator, 'geolocation', {value: kind === 'unsupported' ? undefined : {
      getCurrentPosition: (_success: unknown, failure: (error: {code: number}) => void) => failure({code: kind === 'timeout' ? 3 : 2}),
    }}), kind);
    await page.goto('/basket'); await ready(page); await enable(page);
    await page.getByRole('button', {name: 'Use my location', exact: true}).click();
    await expect(page.locator('.nearby-feedback')).toContainText(kind === 'unsupported' ? 'cannot share a location' : kind === 'timeout' ? 'timed out' : 'unavailable');
    await manual(page); await compare(page); await page.close();
  }
});

test('nearby controls and long results remain usable at phone widths, touch, keyboard, landscape and reflow', async ({browser, request}) => {
  const estimatedOut = resolve('../../data/locations/google-estimates-2026-11-25/screenshots');
  mkdirSync(estimatedOut, {recursive: true});
  await request.post('http://127.0.0.1:18181/test-state', {data: {mode: 'nearby-estimated'}});
  const context = await browser.newContext({hasTouch: true, isMobile: true, viewport: {width: 320, height: 844}});
  const page = await context.newPage(); const errors: string[] = []; page.on('pageerror', error => errors.push(error.message)); await seed(page);
  await page.route('**/media/items/**/*.webp', route => route.abort('failed'));
  for (const width of [320, 360, 390, 430]) {
    await page.setViewportSize({width, height: 844}); await page.goto('/basket'); await ready(page);
    await page.locator('.nearby-toggle').tap(); await manual(page); await fit(page);
    await expect(page.locator('.nearby-selected')).toContainText('estimated location');
    if ([320, 390].includes(width)) {
      await page.screenshot({path: resolve(estimatedOut, `fixture-${width}-editor.png`), fullPage: true});
      await page.locator('.nearby-panel').scrollIntoViewIfNeeded(); await page.screenshot({path: resolve(estimatedOut, `fixture-${width}-nearby.png`)});
    }
    for (const label of await page.locator('.nearby-radius > label').all()) { const box = await label.boundingBox(); expect(box!.height).toBeGreaterThanOrEqual(44); }
    await compare(page); const store = page.locator('.basket-store').first(); await store.scrollIntoViewIfNeeded(); await fit(page);
    await expect(store.locator('.basket-store-distance')).toContainText('estimated location');
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(estimatedOut, `fixture-${width}-results.png`)});
    await store.locator('summary').tap(); await fit(page);
    await expect(store.getByRole('link', {name: /Google Maps/})).toHaveCount(0);
    if ([320, 390].includes(width)) await page.screenshot({path: resolve(estimatedOut, `fixture-${width}-expanded.png`)});
    await store.locator('summary').tap();
  }
  for (const viewport of [{width: 844, height: 390}, {width: 1440, height: 1000}]) { await page.setViewportSize(viewport); await fit(page); }
  await page.screenshot({path: resolve(estimatedOut, 'fixture-desktop.png')});
  await page.setViewportSize({width: 780, height: 1000}); await page.evaluate(() => {document.documentElement.style.zoom = '2';}); await fit(page);
  await page.evaluate(() => {document.documentElement.style.zoom = '';});
  await page.getByRole('radio', {name: '10 km', exact: true}).focus(); await page.keyboard.press('Space');
  await expect(page.getByRole('radio', {name: '10 km', exact: true})).toBeChecked(); await compare(page); await fit(page);
  expect(errors).toEqual([]); await context.close();
});
