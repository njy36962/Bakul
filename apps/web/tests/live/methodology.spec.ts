import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test} from '@playwright/test';
import {dataStatusSchema} from '../../src/lib/contracts.ts';
import {formatDate} from '../../src/lib/format.ts';

test('built methodology page displays live source-refresh dates without retired forecast sections', async ({page, request}) => {
  const output = resolve('../../.cache/browser-captures/methodology-web'); mkdirSync(output, {recursive: true});
  const retired = await request.get('http://127.0.0.1:8000/api/v1/model-performance'); expect(retired.status()).toBe(404);
  const source = dataStatusSchema.parse(await (await request.get('http://127.0.0.1:8000/api/v1/data-status')).json());
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({width, height: width === 1440 ? 1000 : 844});
    const response = await page.goto('/about-data'); expect(response?.headers()['cache-control']).toBe('no-store');
    await expect(page.locator('.basket-navigation')).toHaveAttribute('data-enhanced', 'true');
    await expect(page.locator('.methodology-facts').first()).toContainText(formatDate(source.max_observed_on, true));
    await expect(page.locator('.methodology-facts').first()).toContainText('Last successful refresh job');
    await expect(page.locator('#model-performance')).toHaveCount(0);
    await page.screenshot({path: resolve(output, `real-${width}-source.png`)});
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  expect(errors).toEqual([]);
});
