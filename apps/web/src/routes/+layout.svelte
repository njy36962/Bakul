<script lang="ts">
  import '@fontsource-variable/albert-sans';
  import '../app.css';
  import { onMount } from 'svelte';
  import { createBasketContext } from '#lib/basket-context.svelte.ts';

  let { children } = $props();
  const basket = createBasketContext();
  onMount(() => basket.initialize());
</script>

{@render children()}
