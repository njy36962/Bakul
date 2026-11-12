<script lang="ts">
  import { page } from '$app/state';
  import BasketMark from '#lib/components/BasketMark.svelte';
</script>

<svelte:head><title>Page unavailable | Bakul</title></svelte:head>
<main class="page-shell error-page">
  <a class="brand" href="/"><BasketMark /><span>Bakul</span></a>
  <div class="notice error-notice"><h1>{page.status === 404 ? 'This page is not available' : 'The page could not be loaded'}</h1><p>Return to the pilot comparison to explore dated grocery prices in Johor Bahru and Kinta.</p><a class="button primary" href="/items/1">Open standard chicken prices</a></div>
</main>
