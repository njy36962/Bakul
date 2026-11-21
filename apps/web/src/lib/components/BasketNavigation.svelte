<script lang="ts">
  import { page } from '$app/state';
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import { contextNavigationUrl } from '#lib/format.ts';
  const basket = getBasketContext();
  const browseUrl = $derived(contextNavigationUrl('/', page.url.searchParams));
  const basketUrl = $derived(contextNavigationUrl('/basket', page.url.searchParams));
  const methodologyUrl = $derived(contextNavigationUrl('/about-data', page.url.searchParams));
</script>

<nav class="basket-navigation" aria-label="Main navigation" data-enhanced={basket.ready}>
  <a href={browseUrl} aria-current={page.url.pathname === '/' ? 'page' : undefined}>Browse</a>
  <a href={basketUrl} aria-current={page.url.pathname === '/basket' ? 'page' : undefined}>
    Basket
    <span class="basket-count" aria-hidden="true" data-pointer-feedback={basket.lastAdd?.pointer === true}
      data-highlighted={basket.lastAdd?.active === true && basket.lastAdd.pointer}>{basket.ready ? basket.lines.length : '…'}</span>
    {#if basket.ready}<span class="sr-only">{basket.lines.length} {basket.lines.length === 1 ? 'item' : 'items'}</span>{/if}
  </a>
  <a href={methodologyUrl} aria-current={page.url.pathname === '/about-data' ? 'page' : undefined}>About data</a>
</nav>
