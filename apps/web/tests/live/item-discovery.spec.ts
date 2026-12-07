import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';

test('real discovery covers every pilot item and opens exact dated comparisons', async ({ page, request }) => {
  const api = process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN ?? 'http://127.0.0.1:8000';
  const statusResponse = await request.get(`${api}/api/v1/data-status`);
  expect(statusResponse.ok()).toBe(true);
  const status = await statusResponse.json();
  const output = resolve('../../.cache/browser-captures/item-discovery');
  mkdirSync(output, { recursive: true });
  const errors: string[] = [];
  const browserApiRequests: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('request', (request) => { if (request.url().startsWith(api)) browserApiRequests.push(request.url()); });
  const evidence = [];
  for (const district of status.districts) {
    const params = { district: district.district_id, as_of: status.as_of, release_id: status.release_id };
    const expectedResponse = await request.get(`${api}/api/v1/items`, { params });
    expect(expectedResponse.ok()).toBe(true);
    const expected = await expectedResponse.json();
    expect(expected.total).toBe(25);
    expect(expected.categories).toHaveLength(8);
    const response = await page.goto(`/?${new URLSearchParams(params)}`);
    expect(response?.status()).toBe(200);
    expect(await response!.text()).toContain(status.release_id);
    await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
    for (const item of expected.items) {
      const row = page.getByTestId('catalogue-item').filter({ has: page.getByRole('heading', { name: item.item, exact: true }) });
      await expect(row).toContainText(`per ${item.unit}`);
      if (item.lowest_price !== null) await expect(row).toContainText(item.lowest_price);
      else await expect(row).toContainText('No recent price');
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    evidence.push({ district: district.district_id, items: expected.total,
      categories: expected.categories.length, fresh_items: expected.items.filter((item: { status: string }) => item.status === 'available').length });
    if (district.district_id === 'pilot-district-1') {
      await page.screenshot({ path: resolve(output, 'desktop.png'), fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      await page.screenshot({ path: resolve(output, 'mobile.png'), fullPage: true });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.setViewportSize({ width: 1440, height: 1000 });
    }
  }
  const district = 'pilot-district-2';
  await page.goto(`/?district=${district}&q=1110&category=TELUR&as_of=${status.as_of}&release_id=${status.release_id}`);
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
  await page.getByTestId('catalogue-item').click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('TELUR AYAM GRED B');
  await expect(page.locator('.price-unit, .unit-tag')).toContainText('30 biji');
  const metadataResponse = await request.get(`${api}/api/v1/items/1110`, {
    params: { district, as_of: status.as_of, release_id: status.release_id },
  });
  expect(metadataResponse.ok()).toBe(true);
  const metadata = await metadataResponse.json();
  expect(metadata.item.item_code).toBe(1110);
  expect(metadata.item.unit).toBe('30 biji');
  expect(metadata.available_series).toEqual(['observed_median']);
  const priceResponse = await request.get(`${api}/api/v1/items/1110/prices`, {
    params: { district, as_of: status.as_of, release_id: status.release_id, limit: 100 },
  });
  expect(priceResponse.ok()).toBe(true);
  const prices = await priceResponse.json();
  if (prices.total) await expect(page.locator('.hero-price')).toContainText(prices.prices[0].price);
  await page.getByRole('link', { name: 'Back to items', exact: true }).click();
  await expect(page.getByLabel('Item name or code')).toHaveValue('1110');
  await expect(page.getByLabel('Category', { exact: true })).toHaveValue('TELUR');
  expect(errors).toEqual([]);
  expect(browserApiRequests).toEqual([]);
  writeFileSync(resolve(output, 'live-verification.json'), JSON.stringify({
    verified_at_utc: new Date().toISOString(), comparison_date: status.as_of,
    release_id: status.release_id, source_observed_through: status.max_observed_on,
    districts: evidence, egg_item_code: 1110, egg_unit: prices.item.unit,
    egg_district: district, egg_fresh_premises: prices.total,
    egg_metadata_series: metadata.available_series,
    browser_errors: errors, browser_calls_private_api_directly: false,
    desktop_viewport: '1440x1000', mobile_viewport: '390x844',
  }, null, 2) + '\n');
});
