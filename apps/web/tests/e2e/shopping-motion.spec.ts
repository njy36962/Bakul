import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
});

test('settings fade on pointer input and stay instant when opened by keyboard', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  const settings = page.locator('.catalogue-settings');
  const summary = settings.locator('summary');
  await settings.evaluate((node) => {
    node.addEventListener('toggle', () => {
      node.setAttribute('data-test-entry-opacity', getComputedStyle(node, '::details-content').opacity);
    }, { once: true });
  });
  await summary.click();
  await expect(settings).toHaveAttribute('open', '');
  await expect(settings).toHaveAttribute('data-test-entry-opacity', /^0\./);
  await expect.poll(() => settings.evaluate((node) => getComputedStyle(node, '::details-content').opacity)).toBe('1');
  const duration = () => settings.evaluate((node) => getComputedStyle(node, '::details-content').transitionDuration);
  expect(await duration()).toBe('0.18s');

  await page.emulateMedia({ reducedMotion: 'reduce' });
  expect(await duration()).toBe('0.125s');
  await summary.press('Enter');
  await expect(settings).not.toHaveAttribute('open', '');
  await summary.press('Enter');
  await expect(page.getByLabel('Comparison date')).toBeVisible();
  expect(await duration()).toBe('0s');
});

test('add confirmation is immediate for keyboard and preserves the distinct count on repeat', async ({ page }) => {
  await page.goto('/?q=1110');
  const add = page.getByRole('button', { name: 'Add Grade B chicken eggs to basket' });
  const added = add.locator('.add-basket-confirmation');
  const check = added.locator('.confirmation-check');
  const status = page.locator('.add-basket-control').getByRole('status');
  const badge = page.locator('.basket-count');

  await expect(add).toBeEnabled();
  await add.press('Enter');
  await expect(add).toBeFocused();
  await expect(add).toHaveAttribute('data-confirmed', 'true');
  await expect(added).toHaveCSS('opacity', '1');
  await expect(added).toHaveCSS('transition-duration', '0s');
  await expect(check).toHaveCSS('transform', 'none');
  await expect(check).toHaveCSS('transition-duration', '0s');
  await expect(status).toHaveText('Added to basket. Quantity 1.');
  await expect(page.getByRole('link', { name: 'Basket 1 item', exact: true })).toBeVisible();
  await expect(badge).toHaveAttribute('data-highlighted', 'false');

  await page.reload();
  await expect(badge).toHaveText('1');
  await expect(badge).toHaveAttribute('data-highlighted', 'false');
  await add.click();
  await expect(status).toHaveText('Added to basket. Quantity 2.');
  await expect(added).toHaveCSS('transition-duration', '0.15s');
  await expect(check).toHaveCSS('transition-property', 'transform');
  await expect(check).toHaveCSS('transition-duration', '0.15s');
  await expect(check).toHaveCSS('transform', 'none');
  await expect(badge).toHaveAttribute('data-highlighted', 'true');
  await expect(badge).toHaveText('1');
  await expect(add).toHaveAttribute('data-confirmed', 'false');
  await expect(badge).toHaveAttribute('data-highlighted', 'false');
  await expect(page.locator('.basket-feedback')).toHaveCount(0);
  await page.getByRole('link', { name: 'Basket 1 item', exact: true }).click();
  await page.getByLabel('Quantity of 30 biji').fill('3');
  await expect(badge).toHaveAttribute('data-highlighted', 'false');
  await page.getByRole('button', { name: 'Remove Grade B chicken eggs' }).click();
  await expect(badge).toHaveText('0');
  await expect(badge).toHaveAttribute('data-highlighted', 'false');
});

test('rapid touch adds keep button and badge dimensions stable and respect reduced motion', async ({ browser }, testInfo) => {
  const context = await browser.newContext({ isMobile: true, hasTouch: true, viewport: { width: 320, height: 844 } });
  const page = await context.newPage();
  const badge = page.locator('.basket-count');
  const style = () => badge.evaluate((node) => {
    const cue = getComputedStyle(node, '::before');
    return { opacity: Number(cue.opacity), transform: cue.transform, transition: cue.transitionProperty };
  });

  for (const width of [320, 360, 390, 430, 844, 1440]) {
    await page.setViewportSize({ width, height: width === 844 ? 390 : 844 });
    await page.goto('/');
    const [first, second] = await page.locator('.add-basket-control button').all();
    await expect(first).toBeEnabled();
    await page.evaluate(() => document.fonts.ready);
    const initialButton = (await second.boundingBox())!;
    const initialBadge = (await badge.boundingBox())!;
    if ([320, 390].includes(width)) await page.addStyleTag({ content: ':root { --feedback-duration: 600ms; }' });
    await first.tap();
    await second.tap();
    await expect(second).toHaveAttribute('data-confirmed', 'true');
    await expect(second.locator('.add-basket-label')).toBeHidden();
    await expect(badge).toHaveAttribute('data-highlighted', 'true');
    const currentButton = (await second.boundingBox())!;
    const currentBadge = (await badge.boundingBox())!;
    expect([currentButton.width, currentButton.height]).toEqual([initialButton.width, initialButton.height]);
    expect([currentBadge.width, currentBadge.height]).toEqual([initialBadge.width, initialBadge.height]);
    await expect(badge).toHaveText('2');
    if ([320, 390, 1440].includes(width)) {
      await expect.poll(async () => (await style()).opacity).toBeGreaterThan(0);
      await second.screenshot({ path: testInfo.outputPath(`${width}-add-cue.png`) });
      await page.locator('.header-inner').screenshot({ path: testInfo.outputPath(`${width}-basket-cue.png`) });
      await expect(second.locator('.add-basket-confirmation')).toBeVisible();
      await second.screenshot({ animations: 'disabled', path: testInfo.outputPath(`${width}-add-settled.png`) });
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }

  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/items/1');
  const add = page.locator('.add-basket-control button');
  await expect(add).toBeEnabled();
  await add.tap();
  await expect(add.locator('.add-basket-confirmation')).toHaveCSS('transition-duration', '0.125s');
  await expect(add.locator('.confirmation-check')).toHaveCSS('transform', 'none');
  await expect(add.locator('.confirmation-check')).toHaveCSS('transition-duration', '0s');
  expect(await style()).toMatchObject({ transform: 'none', transition: 'opacity' });

  await page.setViewportSize({ width: 780, height: 1000 });
  await page.evaluate(() => { document.documentElement.style.zoom = '2'; });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await context.close();
});

test('a rejected add keeps the warning visible and leaves the count still', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('bakul.basket.v1', JSON.stringify({ version: 1, lines: [
    { item_code: 1110, item: 'TELUR AYAM GRED B', unit: '30 biji', quantity: '100' },
  ] })));
  await page.goto('/?q=1110');
  const add = page.getByRole('button', { name: 'Add Grade B chicken eggs to basket' });
  await add.click();
  await expect(page.locator('.basket-feedback')).toBeVisible();
  await expect(page.locator('.basket-feedback')).toHaveText('Each item can have a quantity up to 100.');
  await expect(add).toHaveAttribute('data-confirmed', 'false');
  await expect(page.locator('.basket-count')).toHaveText('1');
  await expect(page.locator('.basket-count')).toHaveAttribute('data-highlighted', 'false');
});

test('comparison feedback keeps the pointer and keyboard motion gate', async ({ page }) => {
  await page.goto('/?q=1110');
  await page.getByRole('button', { name: 'Add Grade B chicken eggs to basket' }).click();
  await page.getByRole('link', { name: 'Basket 1 item' }).click();
  const compare = page.getByRole('button', { name: 'Compare recorded prices', exact: true });
  const feedback = page.locator('.basket-comparison-feedback');
  const result = page.getByRole('heading', { name: 'Recorded basket estimates' });
  await expect(compare).toBeEnabled();
  for (const pointer of [true, false]) {
    let send!: () => void;
    const pending = new Promise<void>((resolve) => { send = resolve; });
    await page.route('**/basket/compare', async (route) => {
      await pending;
      await route.continue();
    }, { times: 1 });
    if (pointer) await compare.click();
    else await compare.press('Enter');
    await expect(feedback).toHaveAttribute('data-pointer-feedback', String(pointer));
    expect(await feedback.evaluate((node) => getComputedStyle(node).transitionDuration)).toBe(pointer ? '0.15s' : '0s');
    send();
    await expect(result).toBeFocused();
  }
});
