import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
import {expect, test} from '@playwright/test';
import {modelPerformanceSchema} from '../../src/lib/performance-contract.ts';
import {dataStatusSchema} from '../../src/lib/contracts.ts';
import {formatDate, malaysiaToday} from '../../src/lib/format.ts';

test('built methodology page displays the real dated aggregate snapshot and separate source-refresh dates', async ({page, request}) => {
  const output = resolve('../../.cache/browser-captures/methodology-web'); mkdirSync(output, {recursive: true});
  const api = await request.get('http://127.0.0.1:8000/api/v1/model-performance'); expect(api.status()).toBe(200);
  expect(api.headers()['cache-control']).toBe('no-store'); const performance = modelPerformanceSchema.parse(await api.json());
  expect(performance.as_of).toBe(malaysiaToday()); expect(performance.forecast_enabled).toBe(false);
  expect(performance.report).not.toBeNull(); const report = performance.report!;
  const source = dataStatusSchema.parse(await (await request.get('http://127.0.0.1:8000/api/v1/data-status')).json());
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({width, height: width === 1440 ? 1000 : 844});
    const response = await page.goto('/about-data'); expect(response?.headers()['cache-control']).toBe('no-store');
    await expect(page.locator('.basket-navigation')).toHaveAttribute('data-enhanced', 'true');
    await expect(page.locator('.methodology-facts').first()).toContainText(formatDate(source.max_observed_on, true));
    await expect(page.locator('.methodology-facts').first()).toContainText('Last successful refresh job');
    await page.locator('.methodology-facts').first().evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'}));
    await page.screenshot({path: resolve(output, `real-${width}-source.png`)});
    const evaluation = page.locator('#model-performance'); await expect(evaluation).toContainText('Persistence remains recommended');
    await expect(evaluation).toContainText(`${report.overall.common_scored} common scored targets out of ${report.overall.planned} archived tasks per method`);
    await expect(evaluation).toContainText(formatDate(report.observation_cutoff, true));
    await evaluation.evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'}));
    await page.screenshot({path: resolve(output, `real-${width}-performance.png`)});
    await page.locator('#model-performance > .methodology-subheading').evaluate(node => node.scrollIntoView({block: 'start', behavior: 'instant'}));
    await expect(page.locator('.performance-methods').first()).toContainText(new Intl.NumberFormat('en-MY', {maximumFractionDigits: 4}).format(Number(report.overall.lightgbm_macro_mae)));
    await expect(page.locator('.performance-methods').first()).toContainText(new Intl.NumberFormat('en-MY', {maximumFractionDigits: 4}).format(Number(report.overall.persistence_macro_mase)));
    await page.screenshot({path: resolve(output, `real-${width}-metrics.png`)});
    await page.getByText('Breakdown by days ahead', {exact: false}).click();
    await expect(page.locator('.performance-breakdown').last()).toContainText('1 day ahead at issuance');
    await expect(evaluation).toContainText('Public price forecasts are not approved');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  expect(errors).toEqual([]);
});
