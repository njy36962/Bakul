import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, test, type Page } from '@playwright/test';

const captureDir = resolve('../../.cache/browser-captures/ask-bakul');

async function ready(page: Page) {
  await expect(page.locator('.basket-navigation')).toHaveAttribute('data-enhanced', 'true');
}

async function assertNoOverflow(page: Page) {
  const overflow = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth);
}

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
});

test('navigates to Ask Bakul, cites methodology sources, resolves clarification chip to RecordedPriceCard, and supports reset', async ({ page }) => {
  await page.goto('/?district=pilot-district-1');
  await ready(page);
  await page.getByRole('link', { name: 'Ask', exact: true }).click();
  await expect(page).toHaveURL(/\/ask\?district=pilot-district-1/);
  await expect(page.getByRole('heading', { name: 'Ask Bakul', level: 1 })).toBeVisible();
  await expect(page.getByTestId('ask-area-pill')).toContainText('Johor Bahru');

  // 1. Starter methodology prompt -> cited_answer with clickable [1] opening Sources disclosure.
  await page.getByRole('button', { name: /How old can a price observation be/i }).click();
  const citedReply = page.getByTestId('ask-reply').first();
  await expect(citedReply).toHaveAttribute('data-kind', 'cited_answer');
  await expect(citedReply).toContainText('three calendar days');
  const sources = citedReply.getByTestId('ask-sources');
  await expect(sources).not.toHaveAttribute('open', '');
  await citedReply.getByRole('button', { name: /Source 1:/ }).click();
  await expect(sources).toHaveAttribute('open', '');
  await expect(sources.getByRole('link', { name: /Three-day freshness rule/ })).toHaveAttribute(
    'href',
    '/about-data#comparison-heading',
  );

  // 2. Ambiguous item query via keyboard Enter -> clarification chips -> tap resolves to yellow RecordedPriceCard.
  const input = page.getByTestId('ask-input');
  await input.fill('How much are chicken eggs in Johor Bahru?');
  await input.press('Enter');
  const clarifyReply = page.getByTestId('ask-reply').nth(1);
  await expect(clarifyReply).toHaveAttribute('data-kind', 'clarification');
  await clarifyReply.getByRole('button', { name: /Standard chicken \(1kg\)/ }).click();

  const priceReply = page.getByTestId('ask-reply').nth(2);
  await expect(priceReply).toHaveAttribute('data-kind', 'price_result');
  const priceCard = priceReply.getByTestId('recorded-price-card');
  await expect(priceCard).toHaveAttribute('data-status', 'available');
  await expect(priceCard).toContainText('AYAM BERSIH - STANDARD');
  await expect(priceCard).toContainText('1kg');
  await expect(priceCard).toContainText('MYDIN HYPERMARKET');
  await expect(priceCard.getByRole('link', { name: 'View all stores' })).toHaveAttribute(
    'href',
    '/items/1?district=pilot-district-1',
  );
  await expect(priceCard.getByRole('link', { name: 'Price history' })).toHaveAttribute(
    'href',
    '/items/1?district=pilot-district-1#price-history',
  );

  // 3. New chat clears session state cleanly.
  await page.getByTestId('ask-new-chat').click();
  await expect(page.getByTestId('ask-empty')).toBeVisible();
});

test('renders dynamic v2 cards: greeting, category list, cross-area comparison, highest price, and seamless BM reply', async ({ page }) => {
  mkdirSync(captureDir, { recursive: true });
  await page.goto('/ask?district=pilot-district-1');
  await ready(page);
  const input = page.getByTestId('ask-input');

  // 1. Friendly greeting with clickable capability chips.
  await input.fill('hello');
  await input.press('Enter');
  await expect(page.getByTestId('ask-reply').first()).toHaveAttribute('data-kind', 'greeting');

  // 2. Category browsing with typo ('vegatables') -> CategoryListCard.
  await input.fill('list me all the vegatables available in johor');
  await input.press('Enter');
  const catCard = page.getByTestId('category-list-card').first();
  await expect(catCard).toBeVisible();
  await expect(catCard).toContainText('Vegetables');
  await expect(catCard.getByRole('link', { name: 'Open full category in Browse' })).toHaveAttribute(
    'href',
    '/?district=pilot-district-1&category=SAYUR-SAYURAN',
  );

  // 3. Cross-area comparison -> AreaComparisonCard with yellow lowest highlight.
  await input.fill('compare standard chicken in Johor Bahru vs Kinta');
  await input.press('Enter');
  const cmpCard = page.getByTestId('area-comparison-card').first();
  await expect(cmpCard).toBeVisible();
  await expect(cmpCard).toContainText('Kinta');
  await expect(cmpCard).toContainText('Johor Bahru');
  await expect(cmpCard).toContainText('RM 6.40');

  // 4. Highest recorded price sort -> RecordedPriceCard data-sort="highest".
  await input.fill('most expensive chicken in Johor Bahru');
  await input.press('Enter');
  const highCard = page.getByTestId('recorded-price-card').first();
  await expect(highCard).toHaveAttribute('data-sort', 'highest');
  await expect(highCard).toContainText('Highest recorded price');
  await expect(highCard).toContainText('RM 10.90');

  // 5. Seamless per-message BM reply while global header stays in EN.
  await input.fill('apakah harga ayam');
  await input.press('Enter');
  const bmReply = page.getByTestId('ask-reply').nth(4);
  await expect(bmReply).toHaveAttribute('data-reply-lang', 'ms');
  await expect(bmReply).toContainText('Pilih produk');

  // Capture rendered v2 cards across 320, 390, and 1440px with zero overflow.
  for (const vp of [
    { name: '320', width: 320, height: 640 },
    { name: '390', width: 390, height: 844 },
    { name: '1440', width: 1440, height: 900 },
  ]) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await assertNoOverflow(page);
    await page.screenshot({ path: resolve(captureDir, `ask-v2-cards-${vp.name}.png`), fullPage: true });
  }
});

test('handles stale/no-fresh-price history link, out-of-scope refusal, Ollama offline excerpts, error retry, and BM switch', async ({ page, request }) => {
  await page.goto('/ask');
  await ready(page);

  // Stale / no-fresh-price item -> never shows RM0, surfaces history link.
  const input = page.getByTestId('ask-input');
  await input.fill('Show stale standard chicken price');
  await page.getByTestId('ask-send').click();
  const staleCard = page.getByTestId('recorded-price-card').first();
  await expect(staleCard).toHaveAttribute('data-status', 'no_fresh_price');
  await expect(staleCard).toContainText('No recent price');
  await expect(staleCard).not.toContainText('RM0');
  await expect(staleCard).toContainText('Earlier observed median available');

  // Out-of-scope forecast refusal.
  await input.fill('Predict what chicken will cost next week');
  await page.getByTestId('ask-send').click();
  await expect(page.getByTestId('ask-reply').nth(1)).toHaveAttribute('data-kind', 'out_of_scope');

  // Ollama offline fallback shows verified excerpts instead of blank error.
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'chat-offline' } });
  await input.fill('Why are partial stores separate?');
  await page.getByTestId('ask-send').click();
  const offlineReply = page.getByTestId('ask-reply').nth(2);
  await expect(offlineReply).toHaveAttribute('data-kind', 'unavailable');
  await expect(offlineReply.getByTestId('ask-sources')).toBeVisible();

  // Transport 503 error shows error-notice and supports Try again recovery.
  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'chat-error' } });
  await input.fill('Check freshness');
  await page.getByTestId('ask-send').click();
  await expect(page.getByTestId('ask-error')).toBeVisible();

  await request.post('http://127.0.0.1:18181/test-state', { data: { mode: 'normal' } });
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByTestId('ask-reply').nth(3)).toHaveAttribute('data-kind', 'cited_answer');

  // Switch language to Bahasa Melayu.
  await page.getByRole('button', { name: 'Bahasa Melayu' }).click();
  await expect(page.getByRole('heading', { name: 'Tanya Bakul', level: 1 })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Tanya', exact: true })).toHaveAttribute('aria-current', 'page');
});

test('passes mobile completion gate across 320, 360, 390, 430, landscape, 1440px, and 200% zoom with screenshots', async ({ page }) => {
  mkdirSync(captureDir, { recursive: true });

  const viewports = [
    { name: '320', width: 320, height: 640 },
    { name: '360', width: 360, height: 740 },
    { name: '390', width: 390, height: 844 },
    { name: '430', width: 430, height: 932 },
    { name: 'landscape', width: 844, height: 390 },
    { name: '1440', width: 1440, height: 900 },
  ];

  for (const vp of viewports) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.goto('/ask?district=pilot-district-1');
    await ready(page);
    await assertNoOverflow(page);

    // Check touch targets on primary controls (>= 44px height).
    for (const locator of [
      page.getByRole('link', { name: 'Ask', exact: true }),
      page.getByTestId('ask-input'),
      page.getByTestId('ask-send'),
    ]) {
      const box = await locator.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.height).toBeGreaterThanOrEqual(44);
    }

    if (vp.name === '320' || vp.name === '390' || vp.name === '1440') {
      await page.screenshot({ path: resolve(captureDir, `ask-empty-${vp.name}.png`), fullPage: true });
    }

    // Trigger cited answer + price card and verify zero overflow with long store names & addresses.
    await page.getByRole('button', { name: /How old can a price observation be/i }).click();
    await expect(page.getByTestId('ask-reply').first()).toHaveAttribute('data-kind', 'cited_answer');
    await page.getByTestId('ask-input').fill('What is the lowest recorded price for standard chicken in Johor Bahru?');
    await page.getByTestId('ask-send').click();
    await expect(page.getByTestId('recorded-price-card').first()).toBeVisible();
    await assertNoOverflow(page);

    if (vp.name === '320' || vp.name === '390' || vp.name === '1440') {
      await page.screenshot({ path: resolve(captureDir, `ask-conversation-${vp.name}.png`), fullPage: true });
    }
  }

  // 200% zoom reflow check (640x400 CSS viewport equivalent at 1280x800 200% zoom -> 320px/640px check).
  await page.setViewportSize({ width: 640, height: 450 });
  await page.evaluate(() => {
    document.documentElement.style.fontSize = '200%';
  });
  await assertNoOverflow(page);
});
