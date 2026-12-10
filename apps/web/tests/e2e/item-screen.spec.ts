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
  await expect(page.locator('.price-unit')).toHaveText('per 1kg');
  await expect(page.locator('.item-source-details')).not.toHaveAttribute('open', '');
  await page.getByText('Item details', { exact: true }).click();
  await expect(page.locator('.item-source-details')).toContainText('AYAM BERSIH - STANDARD');
  await expect(page.locator('.item-source-details')).toContainText('PriceCatcher item code 1');
  const address = page.locator('.store-address').first();
  await expect(address.locator('p')).toBeHidden();
  await address.locator('summary').click();
  await expect(address.locator('p')).toBeVisible();
  await expect(page.locator('.hero-price')).toContainText('6.79');
  await expect(page.locator('.store-results')).toContainText('39 stores');
  await expect(page.getByTestId('store-price-row')).toHaveCount(8);
  await expect(page.locator('.price-chart svg')).toBeVisible();
  await expect(page.locator('.product-description')).toContainText('12 Nov 2026');
  expect(errors).toEqual([]);
});

test('district and history controls update shareable URL state', async ({ page }) => {
  await page.goto('/items/1');
  await page.getByText('Comparison settings', { exact: true }).click();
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
  await page.getByText('Comparison settings', { exact: true }).click();
  await page.getByLabel('Comparison date').fill('2026-11-05');
  await page.getByRole('button', { name: 'Update comparison' }).click();
  await expect(page).toHaveURL(/as_of=2026-11-05/);
  await expect(page.locator('.product-description')).toContainText('5 Nov 2026');
  await expect(page.locator('.label-date')).toContainText('4 Nov 2026');
});

test('store search, clear, sorting and show-all controls work', async ({ page }) => {
  await page.goto('/items/1');
  await page.getByText('Find or sort stores', { exact: true }).click();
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
  await expect(page.locator('.product-description')).toContainText('20 Nov 2026');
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
  await expect(page.locator('.unavailable-label')).toContainText('Store prices could not be loaded');
  await expect(page.getByRole('heading', { name: 'Store prices could not be loaded' })).toBeVisible();
  await expect(page.locator('#store-prices').getByRole('link', { name: 'Try again' })).toBeVisible();
  await expect(page.locator('.hero-price')).toHaveCount(0);
});

test('an empty covered range stays unknown and never displays RM0', async ({ page, request }) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'empty' } });
  await page.goto('/items/1');
  await expect(page.getByRole('heading', { name: 'No recorded prices for these dates' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'No fresh price available' })).toBeVisible();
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
  await expect(page.locator('.hero-price')).toBeInViewport();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to prices' })).toBeFocused();
  await page.keyboard.press('Enter');
  await page.getByText('Comparison settings', { exact: true }).press('Enter');
  await page.getByLabel('Compare in').focus();
  await expect(page.getByLabel('Compare in')).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await expect(page.locator('.hero-price')).toContainText('6.79');
});

test('store comparison shares the desktop viewport and follows the item profile on phones', async ({ browser, request }, testInfo) => {
  await request.post(`${mockOrigin}/test-state`, { data: { mode: 'brands' } });
  const context = await browser.newContext({ isMobile: true, hasTouch: true, viewport: { width: 320, height: 844 } });
  const page = await context.newPage();
  for (const width of [320, 360, 390, 430, 844, 959, 960, 1440]) {
    await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
    await page.goto(width === 390 ? '/items/1' : '/items/47');
    await expect(page.getByRole('button', { name: /Add .* to basket/ })).toBeEnabled();
    await page.evaluate(() => document.fonts.ready);
    const takeScreenshot = [320, 390, 1440].includes(width);
    const overview = page.locator('.product-overview');
    const storePanel = page.locator('#store-prices');
    const compare = overview.getByRole('link', { name: 'Compare 39 stores' });
    const add = overview.getByRole('button', { name: /Add .* to basket/ });
    const profileBox = (await page.locator('.item-profile').boundingBox())!;
    const storeBox = (await storePanel.boundingBox())!;
    const photo = (await overview.locator('.item-photo-frame').boundingBox())!;
    expect(photo.width).toBeCloseTo(photo.height, 0);
    await expect(overview.locator('.unit-tag')).toContainText('1kg');
    for (const control of [compare, add]) {
      const box = (await control.boundingBox())!;
      expect(box.width).toBeGreaterThanOrEqual(44);
      expect(box.height).toBeGreaterThanOrEqual(44);
    }
    if (width >= 960) {
      expect(storeBox.x).toBeGreaterThan(profileBox.x + profileBox.width);
      expect(storeBox.y).toBeCloseTo(profileBox.y, 0);
      await expect(storePanel.getByTestId('store-price-row').first()).toBeInViewport();
    } else {
      expect(storeBox.y).toBeGreaterThan(profileBox.y + profileBox.height);
    }
    if (takeScreenshot) await expect(storePanel.locator('.hero-price')).toBeInViewport();
    const position = () => overview.evaluate((node) => {
      const { left, top, width, height } = node.getBoundingClientRect();
      return { left: left + scrollX, top: top + scrollY, width, height };
    });
    const bounds = await position();
    if (takeScreenshot) await page.screenshot({ path: testInfo.outputPath(`${width}-item.png`) });
    await page.getByText('Item details', { exact: true }).tap();
    await expect(page.locator('.item-photo-credit')).toBeVisible();
    expect(await position()).toEqual(bounds);
    if (takeScreenshot) await page.locator('.item-shell').screenshot({ path: testInfo.outputPath(`${width}-item-open.png`) });
    await expect(page.locator('.price-label a[href="#store-prices"]')).toHaveCount(0);
    await compare.tap();
    await expect(page).toHaveURL(/#store-prices$/);
    const firstRow = page.getByTestId('store-price-row').first();
    const address = firstRow.locator('.store-address');
    const badge = firstRow.locator('.store-logo-badge');
    const badgeBefore = (await badge.boundingBox())!;
    const rowBefore = (await firstRow.boundingBox())!;
    expect(Math.abs(rowBefore.height - badgeBefore.height - 17)).toBeLessThan(1);
    await expect(firstRow.locator('.store-price-unit')).toHaveText('per 1kg');
    if (width > 650) {
      const date = (await firstRow.locator('.recorded-column time').boundingBox())!;
      const price = (await firstRow.locator('.store-price').boundingBox())!;
      const priceUnit = (await firstRow.locator('.store-price-unit').boundingBox())!;
      expect(Math.abs(date.y + date.height / 2 - (price.y + priceUnit.y + priceUnit.height) / 2)).toBeLessThan(3);
    }
    await address.locator('summary').tap();
    const addressBox = await address.locator('p').boundingBox();
    if (width <= 430) {
      expect(addressBox!.width).toBeGreaterThan(rowBefore.width * 0.95);
      expect((await badge.boundingBox())!.height).toBeCloseTo(badgeBefore.height, 0);
    }
    if (takeScreenshot) await page.locator('#store-prices').screenshot({ path: testInfo.outputPath(`${width}-stores.png`) });
    await page.getByText('Find or sort stores', { exact: true }).tap();
    const sort = page.getByLabel('Sort by');
    await sort.selectOption('name');
    expect(await sort.evaluate((node) => Number.parseFloat(getComputedStyle(node).paddingInlineEnd))).toBeGreaterThanOrEqual(36);
    await expect(sort).toHaveCSS('appearance', 'none');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.emulateMedia({ forcedColors: 'active' });
  await expect(page.getByLabel('Sort by')).toHaveCSS('appearance', 'auto');
  await page.setViewportSize({ width: 780, height: 1000 });
  await page.evaluate(() => { document.documentElement.style.zoom = '2'; });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await context.close();
});
