import { mkdirSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test } from '@playwright/test';

test('real pilot photos render, retain credits and keep exact price identities', async ({ page, request }) => {
  const api = process.env.BAKUL_BIJAK_LIVE_API_ORIGIN ?? process.env.BAKUL_LIVE_API_ORIGIN ?? 'http://127.0.0.1:8000';
  const statusResponse = await request.get(`${api}/api/v1/data-status`);
  expect(statusResponse.ok()).toBe(true);
  const status = await statusResponse.json();
  const output = resolve(process.env.BAKUL_BIJAK_LAYOUT_CAPTURES ?? process.env.BAKUL_LAYOUT_CAPTURES ?? '../../.cache/browser-captures/media');
  mkdirSync(output, { recursive: true });
  const errors: string[] = [];
  const externalRequests: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (!['127.0.0.1', 'localhost'].includes(url.hostname)) externalRequests.push(request.url());
  });
  const districts = [];
  for (const district of status.districts) {
    const params = { district: district.district_id, as_of: status.as_of, release_id: status.release_id };
    const expectedResponse = await request.get(`${api}/api/v1/items`, { params });
    expect(expectedResponse.ok()).toBe(true);
    const expected = await expectedResponse.json();
    expect(expected.items).toHaveLength(25);
    expect(expected.items.every((item: { image: { author: string } | null }) =>
      item.image?.author === 'KPDN / PriceCatcher')).toBe(true);
    await page.goto(`/?${new URLSearchParams(params)}`);
    await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
    const photos = page.getByTestId('item-photo');
    await expect(photos).toHaveCount(25);
    for (let index = 0; index < 25; index++) {
      const photo = photos.nth(index);
      await photo.scrollIntoViewIfNeeded();
      await expect.poll(() => photo.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
      await expect(photo).toHaveAttribute('alt', /^Product reference photo for \S/);
      expect(expected.items[index].image.variants.map((variant: { url: string }) => variant.url))
        .toContain(await photo.getAttribute('src'));
      await expect(page.getByTestId('catalogue-item').nth(index)).toContainText(`per ${expected.items[index].unit}`);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.locator('#image-credits > summary').click();
    await expect(page.locator('#image-credits li')).toHaveCount(25);
    await expect(page.locator('#image-credits')).toContainText('KPDN / PriceCatcher');
    districts.push({ district: district.district_id, images_decoded: 25,
      release_id: expected.release_id, asset_ids: expected.items.map((item: { image: { asset_id: string } }) => item.image.asset_id) });
    if (district.district_id === 'pilot-district-1') {
      // Keep the overview screenshots compact; full-page detail views capture attribution too.
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      await page.screenshot({ path: resolve(output, 'catalogue-desktop.png') });
      await page.setViewportSize({ width: 390, height: 844 });
      await page.screenshot({ path: resolve(output, 'catalogue-mobile.png'), fullPage: true });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.setViewportSize({ width: 1440, height: 1000 });
    }
  }
  await page.goto(`/items/1110?district=pilot-district-2&as_of=${status.as_of}&release_id=${status.release_id}`);
  await expect(page.locator('.price-unit, .unit-tag')).toContainText('30 biji');
  await expect(page.getByTestId('item-photo')).toBeVisible();
  await expect.poll(() => page.getByTestId('item-photo').evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
  await expect(page.locator('.item-photo-credit')).toContainText('KPDN / PriceCatcher');
  await expect(page.locator('.item-photo-credit')).toContainText('KPDN permission for Bakul');
  await expect(page.locator('.item-photo-note')).toContainText('pack count are not verified');
  await page.screenshot({ path: resolve(output, 'item-desktop.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: resolve(output, 'item-mobile.png'), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
  expect(externalRequests).toEqual([]);
  writeFileSync(resolve(output, 'live-verification.json'), JSON.stringify({
    verified_at_utc: new Date().toISOString(), comparison_date: status.as_of,
    source_observed_through: status.max_observed_on, price_release_id: status.release_id,
    observation_rows: status.row_count, districts, egg_unit: '30 biji',
    browser_errors: errors, external_browser_requests: externalRequests,
    desktop_viewport: '1440x1000', mobile_viewport: '390x844',
  }, null, 2) + '\n');
});
