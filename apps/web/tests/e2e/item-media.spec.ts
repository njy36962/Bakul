import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
});

test('catalogue photos have responsive variants, captions and per-page credits', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');
  const photo = page.getByTestId('catalogue-item').first().getByTestId('item-photo');
  await expect(photo).toBeVisible();
  await expect(photo).toHaveAttribute('loading', 'lazy');
  await expect(photo).toHaveAttribute('srcset', /160w/);
  await expect.poll(() => photo.evaluate((image: HTMLImageElement) =>
    image.complete && image.naturalWidth > 0)).toBe(true);
  await expect(page.getByTestId('catalogue-item').first()).toContainText('Product reference photo');
  await expect(page.getByRole('link', { name: 'Photo credits', exact: true })).toHaveCount(0);
  await expect(page.locator('#image-credits > summary')).toHaveText('Photo credits 25 images');
  await page.locator('#image-credits > summary').click();
  await expect(page.locator('#image-credits')).toHaveAttribute('open', '');
  await expect(page.locator('#image-credits li')).toHaveCount(25);
  await expect(page.locator('#image-credits')).toContainText('KPDN / PriceCatcher');
  await page.getByLabel('Item name or code').fill('1110');
  await page.getByRole('button', { name: 'Search items' }).click();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
  await expect(page.locator('#image-credits li')).toHaveCount(1);
  await page.getByTestId('catalogue-item').click();
  await expect(page.locator('.price-label .price-unit')).toContainText('30 biji');
  await expect(page.locator('.item-source-details')).toContainText('pack count are not verified');
  await expect(page.locator('.item-photo-credit')).toContainText('KPDN permission for Bakul');
  await expect(page.locator('.storefront-mark').first()).toBeVisible();
  expect(errors).toEqual([]);
});

test('broken media falls back and does not remove recorded prices', async ({ page }) => {
  await page.route('**/media/**/*.webp', (route) => route.abort('failed'));
  await page.goto('/items/1');
  await expect(page.getByTestId('item-photo-fallback')).toBeVisible();
  await expect(page.locator('.hero-price')).toContainText('6.79');
  await expect(page.locator('.item-photo-detail')).toContainText('Photo unavailable');
  await page.goto('/?q=1110');
  await expect(page.getByTestId('item-photo-fallback')).toBeVisible();
  await page.unroute('**/media/**/*.webp');
  await page.getByLabel('Item name or code').fill('114');
  await page.getByRole('button', { name: 'Search items' }).click();
  await expect(page.getByTestId('item-photo')).toBeVisible();
  await expect(page.getByTestId('item-photo-fallback')).toHaveCount(0);
});

test('official reference images stay whole in the narrow catalogue and item frames', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 840 });
  await page.goto('/?q=1110');
  const photo = page.getByTestId('item-photo');
  await expect(photo).toHaveCSS('object-fit', 'contain');
  await expect(page.getByTestId('catalogue-item')).toContainText('Product reference photo');
  await page.getByTestId('catalogue-item').click();
  await expect(photo).toHaveCSS('object-fit', 'contain');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('absent media uses a labelled fallback and mobile photos do not overflow', async ({ page, request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'no-media' } });
  await page.goto('/items/1');
  await expect(page.getByTestId('item-photo-fallback')).toBeVisible();
  await expect(page.locator('.hero-price')).toContainText('6.79');
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/?q=1110');
  await expect(page.getByTestId('item-photo')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByTestId('catalogue-item').click();
  await expect(page.getByTestId('item-photo')).toBeVisible();
  await expect(page.locator('.price-label .price-unit')).toContainText('30 biji');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('an explicit date survives outage recovery', async ({ page, request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'outage' } });
  await page.goto('/items/1?as_of=2026-11-05');
  await expect(page.getByRole('link', { name: 'Try again', exact: true })).toHaveAttribute('href', /as_of=2026-11-05/);
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
  await page.getByRole('link', { name: 'Try again', exact: true }).click();
  await expect(page.locator('.product-description')).toContainText('5 Nov 2026');
  await expect(page.locator('.hero-price')).toBeVisible();
});
