import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
});

test('switches both ways with exact item names, filters and basket quantities', async ({ browser }, testInfo) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  try {
    const page = await context.newPage();
    const path = '/?q=grade+b+chicken+eggs&district=pilot-district-2&category=TELUR&as_of=2026-11-12';
    await page.goto(path);
    await expect(page.locator('html')).toHaveAttribute('lang', 'en-MY');
    await expect(page.getByRole('heading', { name: 'Grade B chicken eggs', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Add Grade B chicken eggs to basket' }).tap();
    await page.getByRole('button', { name: 'Bahasa Melayu', exact: true }).tap();
    await expect(page).toHaveURL(url => url.pathname + url.search === path);
    await expect(page.locator('html')).toHaveAttribute('lang', 'ms-MY');
    await expect(page.getByRole('heading', { name: 'Cari barang dapur' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'TELUR AYAM GRED B', exact: true })).toBeVisible();
    await expect(page.getByLabel('Kawasan perbandingan')).toHaveValue('pilot-district-2');

    for (const width of [320, 360, 390, 430, 844, 1440]) {
      await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
      const toggle = page.getByRole('button', { name: 'English', exact: true });
      await expect(toggle).toBeVisible();
      expect((await toggle.boundingBox())?.height).toBeGreaterThanOrEqual(44);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      if ([320, 390, 1440].includes(width)) await page.screenshot({ path: testInfo.outputPath(`${width}-bm-browse.png`) });
    }

    await page.getByRole('heading', { name: 'TELUR AYAM GRED B', exact: true }).tap();
    await expect(page.getByRole('heading', { level: 1, name: 'TELUR AYAM GRED B' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Rekod harga kedai' })).toBeVisible();
    await page.getByRole('link', { name: /^Bakul/ }).tap();
    await expect(page.getByRole('heading', { name: 'Bakul saya' })).toBeVisible();
    await expect(page.getByLabel('Kuantiti bagi 30 biji')).toHaveValue('1');
    const posted = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/basket/compare'));
    await page.getByRole('button', { name: 'Bandingkan rekod harga' }).tap();
    expect((await posted).postDataJSON().items[0]).toMatchObject({
      item_code: 1110, expected_item: 'TELUR AYAM GRED B', expected_unit: '30 biji',
    });
    await expect(page.getByRole('heading', { name: 'Anggaran kos bakul' })).toBeVisible();
    await page.getByRole('button', { name: 'English', exact: true }).press('Enter');
    await expect(page.locator('html')).toHaveAttribute('lang', 'en-MY');
    await expect(page.getByRole('heading', { name: 'Grade B chicken eggs' })).toBeVisible();
    await page.reload();
    await expect(page.getByLabel('Quantity of 30 biji')).toHaveValue('1');
  } finally {
    await context.close();
  }
});

test('stores the language and renders translated names without JavaScript', async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
  try {
    const page = await context.newPage();
    await page.goto('/?q=1110');
    await page.getByRole('button', { name: 'Bahasa Melayu', exact: true }).click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'ms-MY');
    await expect(page).toHaveURL(/\?q=1110$/);
    await expect(page.getByRole('heading', { name: 'TELUR AYAM GRED B', exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Cari barang dapur' })).toBeVisible();
  } finally {
    await context.close();
  }
});
