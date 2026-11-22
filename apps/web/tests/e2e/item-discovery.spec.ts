import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
});

test('home lists exact items and units, with source categories in the filters', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Find an item', exact: true })).toBeVisible();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
  await expect(page.getByLabel('Category').locator('option')).toHaveCount(9);
  const eggs = page.getByTestId('catalogue-item').filter({ hasText: 'Grade B chicken eggs' });
  await expect(eggs).toHaveAttribute('href', /^\/items\/1110\?/);
  await expect(eggs).not.toContainText('Quoted unit:');
  await expect(eggs).toContainText('per 30 biji');
});

test('catalogue photos reach the Add button and desktop fits three cards across', async ({ browser }, testInfo) => {
  const context = await browser.newContext({ hasTouch: true, isMobile: true, viewport: { width: 320, height: 844 } });
  const page = await context.newPage();
  await page.goto('/');
  const cards = page.locator('.catalogue-list > li');
  await expect(cards.first().getByRole('button')).toBeEnabled();
  await page.evaluate(() => document.fonts.ready);

  for (const width of [320, 360, 390, 430, 844, 1024, 1440]) {
    await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
    const positions = await cards.evaluateAll((rows) => rows.slice(0, 4).map((row) => {
      const card = row.getBoundingClientRect();
      const photo = row.querySelector('.item-photo-frame')!.getBoundingClientRect();
      const add = row.querySelector('button')!.getBoundingClientRect();
      return { top: card.top, photoBottom: photo.bottom, addBottom: add.bottom };
    }));
    for (const position of positions) expect(position.photoBottom).toBeCloseTo(position.addBottom, 0);
    if (width >= 1024) {
      expect(positions[1].top).toBe(positions[0].top);
      expect(positions[2].top).toBe(positions[0].top);
      expect(positions[2].addBottom).toBe(positions[0].addBottom);
      expect(positions[3].top).toBeGreaterThan(positions[0].top);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if ([320, 390, 1440].includes(width)) {
      await cards.first().scrollIntoViewIfNeeded();
      await page.screenshot({ path: testInfo.outputPath(`${width}-browse.png`) });
    }
  }

  await page.setViewportSize({ width: 780, height: 1000 });
  await page.evaluate(() => { document.documentElement.style.zoom = '2'; });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await context.close();
});

test('search, category and district persist into exact item comparison and return', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');
  await page.getByLabel('Item name or code').fill('AYAM');
  await page.getByRole('button', { name: 'Search items' }).click();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(2);
  await page.getByText('Date and category', { exact: true }).click();
  await page.getByLabel('Category', { exact: true }).selectOption('TELUR');
  await page.getByLabel('Compare in', { exact: true }).selectOption('pilot-district-2');
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
  await expect(page).toHaveURL(/district=pilot-district-2/);
  await page.getByTestId('catalogue-item').click();
  await expect(page).toHaveURL(/\/items\/1110\?.*release_id=/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Grade B chicken eggs');
  await expect(page.locator('.price-unit, .unit-tag')).toContainText('30 biji');
  await expect(page.locator('.product-description')).toContainText('Kinta');
  await page.getByRole('link', { name: '7 days', exact: true }).click();
  await expect(page).toHaveURL(/q=AYAM/);
  await page.getByRole('link', { name: 'Back to items', exact: true }).click();
  await expect(page.getByLabel('Category', { exact: true })).toHaveValue('TELUR');
  await expect(page.getByLabel('Item name or code')).toHaveValue('AYAM');
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
});

test('debounced searches keep the newest query when older requests finish later', async ({ page, request }) => {
  await page.goto('/');
  await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'slow' } });
  const search = page.getByLabel('Item name or code');
  const firstSearch = page.waitForRequest((request) => request.url().includes('__data') &&
    new URL(request.url()).searchParams.get('q') === 'ayam');
  await search.fill('ayam');
  await firstSearch;
  await search.fill('tomato');
  await expect(page).toHaveURL(/q=tomato/);
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
  await expect(page.getByTestId('catalogue-item')).toContainText('Tomatoes');
  await expect(search).toHaveValue('tomato');
});

test('empty search is actionable and clear restores the catalogue', async ({ page }) => {
  await page.goto('/?q=does-not-exist&category=TELUR');
  await expect(page.getByRole('heading', { name: 'No exact items match these filters' })).toBeVisible();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(0);
  await page.getByRole('link', { name: 'Show all pilot items' }).click();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
});

test('stale and absent observations never become zero-price comparisons', async ({ page, request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'stale' } });
  await page.goto('/');
  await expect(page.getByText('The source observations are older than three days.', { exact: true })).toBeVisible();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
  await expect(page.locator('.catalogue-price')).toHaveCount(0);
  await expect(page.locator('.catalogue-unavailable')).toHaveCount(25);
  await expect(page.getByTestId('catalogue-item').first()).not.toContainText('RM0');
});

test('catalogue outage can retry and invalid URL offers reset', async ({ page, request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'outage' } });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Items are temporarily unavailable' })).toBeVisible();
  expect(await page.getByRole('link', { name: 'Try again', exact: true }).getAttribute('href')).not.toContain('as_of');
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
  await page.getByRole('link', { name: 'Try again', exact: true }).click();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
  await page.goto('/?district=unknown');
  await expect(page.getByRole('heading', { name: 'Check your item search' })).toBeVisible();
  await page.getByRole('link', { name: 'Reset search and filters' }).click();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(25);
});

test('pagination pins release and date; first page restores the beginning', async ({ page, request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'paged' } });
  await page.goto('/');
  await expect(page.getByTestId('catalogue-item').first()).toHaveAttribute('href', /^\/items\/1\?/u);
  await page.getByRole('link', { name: 'Next page', exact: true }).click();
  await expect(page).toHaveURL(/cursor=2&release_id=/);
  await expect(page.getByTestId('catalogue-item').first()).toHaveAttribute('href', /^\/items\/88\?/u);
  await page.getByRole('link', { name: 'First page', exact: true }).click();
  await expect(page.getByTestId('catalogue-item').first()).toHaveAttribute('href', /^\/items\/1\?/u);
});

test('mobile catalogue fits and supports keyboard search and browser history', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');
  await expect(page.locator('.catalogue-price').first()).toBeInViewport();
  await expect(page.getByLabel('Comparison date')).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByLabel('Item name or code').focus();
  await page.keyboard.type('1110');
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
  await page.getByTestId('catalogue-item').click();
  await expect(page).toHaveURL(/\/items\/1110/);
  await page.goBack();
  await expect(page.getByLabel('Item name or code')).toHaveValue('1110');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('native GET search works with JavaScript disabled', async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto('http://127.0.0.1:4174/');
  await page.getByLabel('Item name or code').fill('1110');
  await page.getByRole('button', { name: 'Search items' }).click();
  await expect(page.getByTestId('catalogue-item')).toHaveCount(1);
  await expect(page.getByTestId('catalogue-item')).toContainText('30 biji');
  await context.close();
});
