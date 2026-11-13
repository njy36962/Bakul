import { expect, test } from '@playwright/test';

const mockOrigin = 'http://127.0.0.1:18181';
test.beforeEach(async ({ request }) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'normal' } });
});

test('shows the exact item, dated eligible prices and a rendered history chart', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/items/1');
  await expect(page.getByRole('heading', { name: 'Standard chicken', exact: true })).toBeVisible();
  await expect(page.getByText('AYAM BERSIH - STANDARD', { exact: true }).first()).toBeVisible();
  await expect(page.locator('.unit-tag')).toHaveText('Quoted unit: 1kg');
  await expect(page.locator('.hero-price')).toContainText('6.79');
  await expect(page.locator('.store-results')).toContainText('39 stores');
  await expect(page.getByTestId('store-price-row')).toHaveCount(8);
  await expect(page.locator('.price-chart svg')).toBeVisible();
  await expect(page.locator('.comparison-context')).toContainText('12 Nov 2026');
  expect(errors).toEqual([]);
});

test('district and history controls update shareable URL state', async ({ page }) => {
  await page.goto('/items/1');
  await page.getByLabel('Compare in').selectOption('pilot-district-2');
  await page.getByRole('button', { name: 'Update comparison' }).click();
  await expect(page).toHaveURL(/district=pilot-district-2/);
  await expect(page.locator('.store-results')).toContainText('20 stores');
  await expect(page.locator('.product-description')).toContainText('Kinta');
  await page.getByRole('link', { name: '7 days', exact: true }).click();
  await expect(page).toHaveURL(/days=7/);
  expect(new URL(page.url()).searchParams.get('district')).toBe('pilot-district-2');
  expect(new URL(page.url()).searchParams.get('as_of')).toBe('2026-11-12');
  await expect(page.locator('.chart-context')).toContainText('7 days');
});

test('an explicit comparison date stays explicit', async ({ page }) => {
  await page.goto('/items/1');
  await page.getByLabel('Comparison date').fill('2026-11-05');
  await page.getByRole('button', { name: 'Update comparison' }).click();
  await expect(page).toHaveURL(/as_of=2026-11-05/);
  await expect(page.locator('.comparison-context')).toContainText('5 Nov 2026');
  await expect(page.locator('.label-date')).toContainText('4 Nov 2026');
});

test('store search, clear, sorting and show-all controls work', async ({ page }) => {
  await page.goto('/items/1');
  await page.getByLabel('Find a store').fill('no-such-store-fixture');
  await expect(page.getByRole('heading', { name: 'No stores match your search' })).toBeVisible();
  await page.getByRole('button', { name: 'Clear search' }).click();
  await expect(page.getByTestId('store-price-row')).toHaveCount(8);
  await page.getByRole('button', { name: 'Show all 39 stores' }).click();
  await expect(page.getByTestId('store-price-row')).toHaveCount(39);
  await page.getByLabel('Sort by').selectOption('name');
  const names = await page.locator('.store-name').allTextContents();
  expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)));
  await page.getByRole('button', { name: 'Show fewer stores' }).click();
  await expect(page.getByTestId('store-price-row')).toHaveCount(8);
});

test('the accessible daily table retains missing dates and zero contributor counts', async ({ page }) => {
  await page.goto('/items/1');
  await page.locator('.daily-records summary').click();
  const gap = page.locator('.daily-records tbody tr').filter({ hasText: '8 Nov 2026' });
  await expect(gap).toContainText('No observation');
  await expect(gap.locator('td').last()).toHaveText('0');
  await expect(page.locator('.daily-records tbody tr')).toHaveCount(30);
});

test('stale data does not become a current bargain', async ({ page, request }) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'stale' } });
  await page.goto('/items/1');
  await expect(page.locator('.freshness-notice')).toContainText('older than three days');
  await expect(page.getByRole('heading', { name: 'No fresh price available' })).toBeVisible();
  await expect(page.locator('.hero-price')).toHaveCount(0);
  await expect(page.locator('.comparison-context')).toContainText('20 Nov 2026');
});

test('a complete API outage has a working retry', async ({ page, request }) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'outage' } });
  await page.goto('/items/1');
  await expect(page.getByRole('heading', { name: 'Recorded prices are temporarily unavailable' })).toBeVisible();
  expect(await page.getByRole('link', { name: 'Try again', exact: true }).getAttribute('href')).not.toContain('as_of');
  await expect(page.locator('.hero-price')).toHaveCount(0);
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'normal' } });
  await page.getByRole('link', { name: 'Try again', exact: true }).click();
  await expect(page.locator('.hero-price')).toContainText('6.79');
});

test('a prices-only failure keeps valid history and explains the unknown state', async ({ page, request }) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'partial' } });
  await page.goto('/items/1');
  await expect(page.locator('.price-chart svg')).toBeVisible();
  await expect(page.locator('.unavailable-label')).toContainText('Prices could not be loaded');
  await expect(page.getByRole('heading', { name: 'Store prices could not be loaded' })).toBeVisible();
  await expect(page.locator('.hero-price')).toHaveCount(0);
});

test('an empty covered range stays unknown and never displays RM0', async ({ page, request }) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'empty' } });
  await page.goto('/items/1');
  await expect(page.getByRole('heading', { name: 'No recorded prices for these dates' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'No eligible store prices for this date' })).toBeVisible();
  await expect(page.locator('.hero-price')).toHaveCount(0);
});

test('invalid URL state is actionable', async ({ page }) => {
  await page.goto('/items/1?district=unknown');
  await expect(page.getByRole('heading', { name: 'Check your comparison' })).toBeVisible();
  await page.getByRole('link', { name: 'Return to standard chicken' }).click();
  await expect(page.getByRole('heading', { name: 'Standard chicken', exact: true })).toBeVisible();
});

test('mobile layout fits, and keyboard users can reach the comparison', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/items/1');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to prices' })).toBeFocused();
  await page.keyboard.press('Enter');
  await page.getByLabel('Compare in').focus();
  await expect(page.getByLabel('Compare in')).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect(page.locator('.hero-price')).toContainText('6.79');
});
