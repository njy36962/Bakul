import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test} from '@playwright/test';
import {dataStatusSchema, forecastSchema} from '../../src/lib/contracts.ts';
import {malaysiaToday, formatDate} from '../../src/lib/format.ts';

test('real closed forecast endpoint and built item panel preserve current-date context in both districts', async ({page, request}) => {
  const output = resolve('../../.cache/browser-captures/forecast-panel/2026-11-18'); mkdirSync(output, {recursive: true});
  const status = dataStatusSchema.parse(await (await request.get('http://127.0.0.1:8000/api/v1/data-status')).json());
  expect(status.as_of).toBe(malaysiaToday()); expect(status.forecast_enabled).toBe(false);
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  for (const [district, districtName, width] of [['pilot-district-1', 'Johor Bahru', 320], ['pilot-district-2', 'Kinta', 390]] as const) {
    const query = new URLSearchParams({district, as_of: status.as_of, release_id: status.release_id});
    const response = await request.get(`http://127.0.0.1:8000/api/v1/items/1/forecast?${query}`);
    expect(response.status()).toBe(200); expect(response.headers()['cache-control']).toBe('no-store');
    const forecast = forecastSchema.parse(await response.json());
    expect(forecast.release_id).toBe(status.release_id); expect(forecast.as_of).toBe(status.as_of);
    expect(forecast.district.district_id).toBe(district); expect(forecast.reason).toBe('evaluation_in_progress');
    expect(forecast.forecast_enabled).toBe(false); expect(forecast.forecast).toBeNull();
    await page.setViewportSize({width, height: 844}); const navigationResponse = await page.goto(`/items/1?${query}`);
    expect(navigationResponse?.headers()['cache-control']).toBe('no-store');
    await expect(page.getByRole('button', {name: /^Add .+ to basket$/})).toBeEnabled();
    const panel = page.locator('#price-forecast'); await expect(panel).toContainText('Forecast evaluation in progress');
    await expect(panel).toContainText(forecast.item.item); await expect(panel).toContainText(`Quoted unit: ${forecast.item.unit}`);
    await expect(panel).toContainText(`${districtName}, ${formatDate(status.as_of, true)}`);
    await expect(panel).not.toContainText(/RM\s*\d|\d+\.\d{2}/);
    await expect(panel.locator('svg,canvas,img')).toHaveCount(0);
    await expect(page.locator('#store-prices')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await panel.scrollIntoViewIfNeeded(); await page.screenshot({path: resolve(output, `real-${width}-${district}-panel.png`)});
    await panel.locator('summary').click(); await page.screenshot({path: resolve(output, `real-${width}-${district}-methodology.png`)});
  }
  expect(errors).toEqual([]);
});
