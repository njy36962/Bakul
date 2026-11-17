import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test} from '@playwright/test';
import {basketComparisonSchema, storeLocationsSchema} from '../../src/lib/contracts.ts';

const output = resolve('../../.cache/browser-captures/nearby-basket/2026-11-17');
test('real reviewed locations preserve stale today prices and historical navigation restrictions in both districts', async ({page, request}) => {
  mkdirSync(output, {recursive: true});
  const status = await (await request.get('http://127.0.0.1:8000/api/v1/data-status')).json();
  expect(status.status).toBe('stale'); expect(status.max_observed_on).toBe('2026-11-11');
  await page.addInitScript(() => localStorage.setItem('bakul.basket.v1', JSON.stringify({version: 1, lines: [
    {item_code: 1, item: 'AYAM BERSIH - STANDARD', unit: '1kg', quantity: '0.5'},
    {item_code: 1110, item: 'TELUR AYAM GRED B', unit: '30 biji', quantity: '1'},
  ]})));
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  for (const [district, start, verified, total, width] of [
    ['pilot-district-1', '12742', 4, 65, 320], ['pilot-district-2', '20703', 5, 40, 390],
  ] as const) {
    await page.setViewportSize({width, height: 844});
    const locationResponse = await request.get(`/basket/store-locations?district=${district}&release_id=${status.release_id}`);
    expect(locationResponse.headers()['cache-control']).toBe('no-store');
    const locations = storeLocationsSchema.parse(await locationResponse.json());
    expect(locations.verified_count).toBe(verified); expect(locations.total_stores).toBe(total);
    for (const historical of [false, true]) {
      await page.goto(`/basket?district=${district}&release_id=${status.release_id}${historical ? '&as_of=2026-11-11' : ''}`);
      await expect(page.locator('.basket-context-controls')).toHaveAttribute('data-enhanced', 'true');
      await expect(page.getByText('Source observations are older than three days.')).toBeVisible();
      await page.getByRole('checkbox', {name: 'Nearby stores Optional'}).check();
      await expect(page.getByLabel('Or choose a reviewed starting store')).toBeEnabled();
      await page.getByLabel('Or choose a reviewed starting store').selectOption(start);
      const response = page.waitForResponse(response => response.url().endsWith('/basket/compare') && response.request().method() === 'POST');
      await page.getByRole('button', {name: 'Compare recorded prices', exact: true}).click();
      const received = await response; expect(received.status()).toBe(200); expect(received.headers()['cache-control']).toBe('no-store');
      const result = basketComparisonSchema.parse(await received.json());
      expect(result.nearby?.verified_location_count).toBe(verified);
      expect(result.nearby?.excluded_location_count).toBe(total - verified);
      expect(result.as_of).toBe(historical ? '2026-11-11' : status.as_of);
      await expect(page.locator('.basket-results')).toBeVisible();
      if (historical) {
        expect(result.nearby?.navigation_available).toBe(false); expect(result.complete_count + result.partial_count).toBeGreaterThan(0);
        await expect(page.locator('.basket-store-distance').first()).toBeVisible();
        await page.locator('.basket-store summary').first().click(); await expect(page.locator('.store-directions')).toHaveCount(0);
      } else { expect(result.status).toBe('unavailable'); await expect(page.locator('.basket-theory')).toContainText('total is unknown'); }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.locator('.basket-results').scrollIntoViewIfNeeded();
      await page.screenshot({path: resolve(output, `real-${width}-${district}-${historical ? 'historical' : 'today'}.png`)});
    }
  }
  expect(errors).toEqual([]);
});
