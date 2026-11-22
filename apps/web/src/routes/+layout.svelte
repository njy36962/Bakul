<script lang="ts">
  import '@fontsource-variable/albert-sans';
  import '../app.css';
  import { onMount } from 'svelte';
  import { createBasketContext } from '#lib/basket-context.svelte.ts';
  import { preferredLanguage, provideLanguage } from '#lib/language.ts';
  import type { LayoutProps } from './$types';

  let { data, children }: LayoutProps = $props();
  provideLanguage(() => preferredLanguage(data?.language));
  const basket = createBasketContext();
  onMount(() => basket.initialize());
</script>

{@render children()}
