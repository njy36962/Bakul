<script lang="ts">
  import { page } from '$app/state';
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import { contextNavigationUrl } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const basket = getBasketContext();
  const { t } = useLanguage();
  const browseUrl = $derived(contextNavigationUrl('/', page.url.searchParams));
  const basketUrl = $derived(contextNavigationUrl('/basket', page.url.searchParams));
  const askUrl = $derived(contextNavigationUrl('/ask', page.url.searchParams));
  const methodologyUrl = $derived(contextNavigationUrl('/about-data', page.url.searchParams));
</script>

<nav class="basket-navigation" aria-label={t('Main navigation', 'Navigasi utama')} data-enhanced={basket.ready}>
  <a href={browseUrl} aria-current={page.url.pathname === '/' ? 'page' : undefined}>{t('Browse', 'Cari barang')}</a>
  <a href={basketUrl} aria-current={page.url.pathname === '/basket' ? 'page' : undefined}>
    {t('Basket', 'Bakul')}
    <span class="basket-count" aria-hidden="true" data-pointer-feedback={basket.lastAdd?.pointer === true}
      data-highlighted={basket.lastAdd?.active === true && basket.lastAdd.pointer}>{basket.ready ? basket.lines.length : '…'}</span>
    {#if basket.ready}<span class="sr-only">{basket.lines.length} {t(basket.lines.length === 1 ? 'item' : 'items', 'barang')}</span>{/if}
  </a>
  <a href={askUrl} aria-current={page.url.pathname === '/ask' ? 'page' : undefined}>{t('Ask', 'Tanya')}</a>
  <a href={methodologyUrl} aria-current={page.url.pathname === '/about-data' ? 'page' : undefined}>{t('About data', 'Tentang data')}</a>
</nav>
