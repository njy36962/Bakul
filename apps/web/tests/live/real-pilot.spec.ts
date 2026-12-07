import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';

test('real pilot comparison matches the API and renders at desktop and mobile widths', async ({ page, request }) => {
  const api = process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN ?? 'http://127.0.0.1:8000';
  const statusResponse = await request.get(`${api}/api/v1/data-status`);
  expect(statusResponse.ok()).toBe(true);
  const status = await statusResponse.json();
  const output = resolve('../../.cache/browser-captures/first-screen');
  mkdirSync(output, { recursive: true });
  const errors: string[] = [];
  const browserRequests: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('request', (request) => browserRequests.push(request.url()));
  const evidence = [];

  for (const district of ['pilot-district-1', 'pilot-district-2']) {
    const expectedResponse = await request.get(`${api}/api/v1/items/1/prices`, {
      params: { district, release_id: status.release_id, as_of: status.as_of, limit: 100 },
    });
    expect(expectedResponse.ok()).toBe(true);
    const expected = await expectedResponse.json();
    expect(expected.status).toBe('available');
    const response = await page.goto(`/items/1?district=${district}`);
    expect(response?.status()).toBe(200);
    expect(await response!.text()).toContain(status.release_id);
    await expect(page.locator('.hero-price')).toContainText(expected.prices[0].price);
    await expect(page.locator('.store-results')).toContainText(`${expected.total} stores`);
    await expect(page.getByLabel('Comparison date')).toHaveValue(status.as_of);
    await expect(page.locator('.product-description')).toContainText(expected.district.district);
    await expect(page.locator('.price-chart svg')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    evidence.push({ district, total: expected.total, lowest_price: expected.prices[0].price,
      observed_on: expected.prices[0].observed_on, release_id: expected.release_id });
    if (district === 'pilot-district-1') {
      await page.screenshot({ path: resolve(output, 'desktop.png'), fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      await page.screenshot({ path: resolve(output, 'mobile.png'), fullPage: true });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.setViewportSize({ width: 1440, height: 1000 });
    }
  }
  expect(errors).toEqual([]);
  expect(browserRequests.filter((url) => url.startsWith(api))).toEqual([]);
  writeFileSync(resolve(output, 'live-verification.json'), JSON.stringify({
    verified_at_utc: new Date().toISOString(), source_as_of: status.as_of,
    source_observed_through: status.max_observed_on, comparisons: evidence,
    browser_errors: errors, browser_calls_private_api_directly: false,
    desktop_viewport: '1440x1000', mobile_viewport: '390x844',
  }, null, 2) + '\n');
});
