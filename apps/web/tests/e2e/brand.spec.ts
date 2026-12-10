import { expect, test, type Locator } from '@playwright/test';

const fixtureState = 'http://127.0.0.1:18181/test-state';

function contrast(target: Locator, property = 'color', outside = false) {
  return target.evaluate((element, { property, outside }) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const pixel = canvas.getContext('2d', { willReadFrequently: true })!;
    const backgrounds = [];

    for (let layer = outside ? element.parentElement : element; layer; layer = layer.parentElement) {
      backgrounds.push(getComputedStyle(layer).backgroundColor);
    }

    function paint(color: string) {
      pixel.fillStyle = color;
      pixel.fillRect(0, 0, 1, 1);
    }

    function luminance() {
      const [r, g, b] = Array.from(pixel.getImageData(0, 0, 1, 1).data, (value) => {
        const channel = value / 255;
        return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
      });
      return r * 0.2126 + g * 0.7152 + b * 0.0722;
    }

    paint('#fff');
    for (const background of backgrounds.reverse()) paint(background);
    const backing = luminance();
    paint(getComputedStyle(element).getPropertyValue(property).trim());
    const foreground = luminance();
    return (Math.max(foreground, backing) + 0.05) / (Math.min(foreground, backing) + 0.05);
  }, { property, outside });
}

test.beforeEach(async ({ request }) => {
  await request.post(fixtureState, { data: { mode: 'normal' } });
});

test.afterEach(async ({ request }) => {
  await request.post(fixtureState, { data: { mode: 'normal' } });
});

test('serves the woven identity and keeps mobile controls distinct', async ({ page, request }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto('/');
  const brand = page.getByRole('link', { name: 'Bakul Bijak home' });
  const logo = brand.locator('img');
  await expect(logo).toHaveAttribute('src', /\/brand\/anyam-horizontal\.svg$/);
  await expect.poll(() => logo.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  expect((await brand.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  for (const link of await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link').all()) {
    const target = (await link.boundingBox())!;
    expect(target.width).toBeGreaterThanOrEqual(44);
    expect(target.height).toBeGreaterThanOrEqual(44);
  }
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute('content', /^#174a36$/i);

  const manifestUrl = await page.locator('link[rel="manifest"]').getAttribute('href');
  const manifest = await (await request.get(new URL(manifestUrl!, page.url()).href)).json();
  expect(manifest.name).toBe('Bakul Bijak');
  for (const size of ['192x192', '512x512']) {
    const icon = manifest.icons.find((entry: { sizes: string }) => entry.sizes === size);
    expect(icon).toBeTruthy();
    expect((await request.get(new URL(icon.src, new URL(manifestUrl!, page.url())).href)).ok()).toBe(true);
  }

  const input = page.locator('.catalogue-search-controls input[type="search"]');
  const action = page.locator('.catalogue-search-controls button[type="submit"]');
  const current = page.locator('.basket-navigation a[aria-current="page"]');
  await expect(input).toBeVisible();
  await expect(action).toBeVisible();
  await expect(current).toBeVisible();
  expect(await contrast(action)).toBeGreaterThanOrEqual(4.5);
  expect(await contrast(current)).toBeGreaterThanOrEqual(4.5);
  expect(await contrast(input, 'border-top-color', true)).toBeGreaterThanOrEqual(3);
  await input.focus();
  await expect(input).toHaveCSS('outline-style', 'solid');
  expect(await contrast(input, 'outline-color', true)).toBeGreaterThanOrEqual(3);
});

test('wraps the full Malay item name beside its quote on phones', async ({ browser, baseURL }) => {
  const page = await browser.newPage({ baseURL, hasTouch: true, isMobile: true, viewport: { width: 320, height: 800 } });
  try {
    await page.context().addCookies([{ name: 'bakul-language', value: 'ms', url: baseURL! }]);
    await page.goto('/');
    const item = page.getByRole('heading', {
      name: 'UDANG PUTIH/VANNAMEI (TERNAK) (ANTARA 41 HINGGA 60 EKOR SEKILOGRAM)',
      exact: true,
    });
    for (const width of [320, 390]) {
      await page.setViewportSize({ width, height: 800 });
      await expect(item).toBeVisible();
      expect(await item.evaluate((heading) => heading.scrollHeight <= heading.clientHeight + 1)).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
  } finally {
    await page.close();
  }
});

test('keeps prices, chart marks and status copy readable on the shared surfaces', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/items/1');
  const price = page.locator('.hero-price');
  await expect(price).toHaveCSS('font-family', /Work Sans Variable/);
  const loadedWorkSans = await page.evaluate(async () => {
    const faces = await document.fonts.load('650 40px "Work Sans Variable"', 'RM 6.79');
    return faces.some((face) => face.status === 'loaded');
  });
  expect(loadedWorkSans).toBe(true);
  await expect(page.locator('.price-unit')).toHaveText('per 1kg');
  await expect(page.locator('.label-date')).toContainText('11 Nov 2026');
  expect(await contrast(price)).toBeGreaterThanOrEqual(3);
  expect(await contrast(page.locator('.price-unit'))).toBeGreaterThanOrEqual(4.5);
  expect(await contrast(page.locator('.label-date'))).toBeGreaterThanOrEqual(4.5);

  const series = page.locator('.price-chart svg path[stroke="#176247"]').first();
  const tick = page.locator('.price-chart svg text').filter({ hasText: /^RM/ }).first();
  await expect(series).toBeVisible();
  await expect(tick).toBeVisible();
  await expect(tick).toHaveCSS('font-family', /Work Sans Variable/);
  expect(await contrast(series, 'stroke')).toBeGreaterThanOrEqual(3);
  expect(await contrast(tick, 'fill')).toBeGreaterThanOrEqual(4.5);

  await request.post(fixtureState, { data: { mode: 'stale' } });
  await page.goto('/');
  const stale = page.locator('.freshness-notice p');
  await expect(stale).toBeVisible();
  expect(await contrast(stale)).toBeGreaterThanOrEqual(4.5);

  await request.post(fixtureState, { data: { mode: 'outage' } });
  await page.reload();
  const error = page.locator('.error-notice p');
  await expect(error).toBeVisible();
  expect(await contrast(error)).toBeGreaterThanOrEqual(4.5);
});
