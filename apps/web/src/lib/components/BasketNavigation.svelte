<script lang="ts">
  import { page } from '$app/state';
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import { contextNavigationUrl } from '#lib/format.ts';
  const basket = getBasketContext();
  const browseUrl = $derived(contextNavigationUrl('/', page.url.searchParams));
  const basketUrl = $derived(contextNavigationUrl('/basket', page.url.searchParams));
</script>

<nav class="basket-navigation" aria-label="Main navigation">
  <a href={browseUrl} aria-current={page.url.pathname === '/' ? 'page' : undefined}>Browse</a>
  <a href={basketUrl} aria-current={page.url.pathname === '/basket' ? 'page' : undefined}>Basket <span aria-label={`${basket.lines.length} items`}>({basket.ready ? basket.lines.length : '…'})</span></a>
</nav>
