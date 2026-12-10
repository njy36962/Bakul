import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
});

test('mobile grouped filters preserve exact selections and do not overflow', async ({ browser }, testInfo) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 320, height: 844 } });
  try {
    const page = await context.newPage();
    await page.goto('/');
    await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');

    const district = page.getByLabel('Compare in', { exact: true });
    const category = page.getByLabel('Category', { exact: true });
    await expect(district.locator('optgroup[label="Johor"] option')).toHaveText(['All of Johor', 'Johor Bahru, Johor']);
    await expect(district.locator('optgroup[label="Perak"] option')).toHaveText(['All of Perak', 'Kinta, Perak']);
    await page.locator('.catalogue-settings summary').tap();
    await expect(category.locator('optgroup[label="Fresh food and produce"] option[value="TELUR"]')).toHaveCount(1);
    await expect(category.locator('optgroup[label="Dry goods"] option[value="BAWANG"]')).toHaveCount(1);

    for (const width of [320, 360, 390, 430, 844, 1440]) {
      await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      for (const select of [district, category]) {
        const box = await select.boundingBox();
        expect(box?.height).toBeGreaterThanOrEqual(44);
        expect(box!.x + box!.width).toBeLessThanOrEqual(width);
      }
      if (width === 320 || width === 390) {
        await page.screenshot({ path: testInfo.outputPath(`${width}-filters.png`) });
      }
    }

    await district.focus();
    await page.keyboard.press('End');
    await expect(page).toHaveURL(/district=pilot-district-2/);
    await category.selectOption('TELUR');
    await expect(page).toHaveURL(/category=TELUR/);
    await expect(page.getByRole('heading', { name: 'Grade B chicken eggs' })).toBeVisible();
    await category.selectOption('');
    await expect(page).not.toHaveURL(/category=/);
  } finally {
    await context.close();
  }
});
