<script lang="ts">
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import type { BasketComparison } from '#lib/contracts.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name } = useLanguage();
  let { items }: { items: BasketComparison['items'] } = $props();
</script>

<span class="basket-photo-strip" data-testid="basket-store-thumbnails">
  {#each items.slice(0, 3) as entry (entry.item.item_code)}
    <span class="basket-photo-strip-item"><ItemPhoto media={entry.item.image} itemName={name(entry.item)} size="compact" /></span>
  {/each}
  {#if items.length > 3}<span class="basket-photo-overflow">+{items.length - 3}<span class="sr-only"> {t('more priced items', 'lagi barang dengan harga')}</span></span>{/if}
</span>
