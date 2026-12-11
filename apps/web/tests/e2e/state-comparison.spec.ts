import {resolve} from 'node:path';
import {expect, test, type Page} from '@playwright/test';

const api = 'http://127.0.0.1:18181/test-state';
const stateOption = {label: 'All of Johor'};

async function verifyLayout(page: Page) {
  const brand = page.getByRole('link', {name: 'Bakul Bijak home', exact: true});
  const nav = page.getByRole('navigation', {name: 'Main navigation'});
  await expect(brand).toBeVisible();
  await expect(nav).toBeVisible();
  const brandBox = (await brand.boundingBox())!;
  const navBox = (await nav.boundingBox())!;
  expect(brandBox.x + brandBox.width <= navBox.x || brandBox.y + brandBox.height <= navBox.y).toBe(true);
  await expect(page).toHaveTitle(/ \| Bakul Bijak$/);
  await expect(page.locator('meta[name="application-name"]')).toHaveAttribute('content', 'Bakul Bijak');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    await page.evaluate(() => window.innerWidth),
  );
  const select = page.getByLabel('Compare in', {exact: true});
  await expect(select).toBeVisible();
  expect((await select.boundingBox())!.height).toBeGreaterThanOrEqual(44);
}

async function capture(page: Page, name: string, width: number) {
  const directory = process.env.BAKUL_BIJAK_STATE_CAPTURES ?? process.env.BAKUL_STATE_CAPTURES;
  if (directory && [320, 390, 1440].includes(width)) {
    await page.screenshot({path: resolve(directory, `${name}-${width}.png`)});
  }
}

test.beforeEach(async ({request}) => {
  await request.post(api, {data: {mode: 'normal'}});
});

for (const [width, height] of [[320, 800], [360, 800], [390, 844], [430, 900], [844, 390], [1440, 1000]]) {
  test(`keeps the state comparison across shopping screens at ${width}px`, async ({browser, baseURL}) => {
    const mobile = width < 1000;
    const page = await browser.newPage({baseURL, viewport: {width, height}, isMobile: mobile, hasTouch: mobile});
    try {
      await page.goto('/?q=ayam');
      const location = page.getByLabel('Compare in', {exact: true});
      await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');
      await verifyLayout(page);
      const choices = location.locator('optgroup[label="Johor"] option');
      await expect(choices.first()).toHaveText(stateOption.label);
      await expect(choices.last()).toHaveText('Johor Bahru, Johor');
      if (mobile) {
        await location.selectOption(stateOption);
      } else {
        await location.focus();
        await location.press('ArrowUp');
      }
      await expect(page).toHaveURL(/district=state-[a-f0-9]{20}/);
      await expect(page.getByText(/^Lowest recorded prices in Johor as of/)).toBeVisible();
      await verifyLayout(page);
      await capture(page, 'catalogue', width);

      const item = page.getByTestId('catalogue-item').filter({hasText: 'Standard chicken'}).first();
      if (mobile) await item.tap();
      else await item.click();
      await expect(page).toHaveURL(/\/items\/1\?district=state-/);
      await expect(page.getByText('Observed state median', {exact: true})).toBeVisible();
      await page.locator('.item-settings summary').click();
      await verifyLayout(page);
      if (width === 1440) {
        await page.setViewportSize({width: 780, height});
        await page.evaluate(() => { document.documentElement.style.zoom = '2'; });
        await verifyLayout(page);
        await page.evaluate(() => window.scrollTo(0, 0));
        await capture(page, 'item-zoom-200', width);
        await page.evaluate(() => { document.documentElement.style.zoom = ''; });
        await page.setViewportSize({width, height});
      }
      await page.getByRole('heading', {name: 'Price history', exact: true}).scrollIntoViewIfNeeded();
      await capture(page, 'history', width);

      await page.getByRole('button', {name: 'Add Standard chicken to basket', exact: true}).click();
      await page.getByRole('link', {name: /^Basket /}).click();
      await expect(page).toHaveURL(/\/basket\?district=state-/);
      const compare = page.getByRole('button', {name: 'Compare recorded prices', exact: true});
      await expect(compare).toBeEnabled();
      await compare.click();
      await expect(page.getByRole('heading', {name: 'Recorded basket estimates'})).toBeVisible();
      await expect(page.locator('.basket-results-context').first()).toContainText('Johor');
      await page.locator('.basket-settings summary').click();
      await verifyLayout(page);
      await page.getByRole('heading', {name: 'Recorded basket estimates'}).scrollIntoViewIfNeeded();
      await capture(page, 'basket', width);

      await page.getByRole('link', {name: 'About data', exact: true}).click();
      await expect(page).toHaveURL(/\/about-data\?district=state-/);
      await expect(page.getByRole('heading', {name: 'Johor', exact: true})).toBeVisible();
    } finally {
      await page.close();
    }
  });
}

test('handles unavailable state results and keeps the district choices', async ({page, request}) => {
  await page.setViewportSize({width: 320, height: 800});
  await page.goto('/?q=xyz-no-match');
  const location = page.getByLabel('Compare in', {exact: true});
  await expect(page.locator('.catalogue-search-panel')).toHaveAttribute('data-enhanced', 'true');
  await location.selectOption(stateOption);
  await expect(page).toHaveURL(/district=state-/);
  await expect(page.getByRole('heading', {name: 'No exact items match these filters'})).toBeVisible();
  const stateId = new URL(page.url()).searchParams.get('district');
  await location.selectOption('pilot-district-1');
  await expect(page).toHaveURL(/district=pilot-district-1/);

  await request.post(api, {data: {mode: 'stale'}});
  await page.goto(`/?district=${stateId}&q=ayam`);
  await expect(page.getByRole('status').filter({hasText: 'The source observations are older than seven days.'})).toBeVisible();
  await expect(page.getByTestId('catalogue-item').first()).toContainText('No recent price');
  await verifyLayout(page);

  await request.post(api, {data: {mode: 'outage'}});
  await page.reload();
  await expect(page.getByText('The item catalogue could not be loaded. Please try again.')).toBeVisible();
});
