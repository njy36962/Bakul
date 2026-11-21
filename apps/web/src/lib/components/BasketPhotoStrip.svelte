<script lang="ts">
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import type { BasketComparison } from '#lib/contracts.ts';
  let { items }: { items: BasketComparison['items'] } = $props();
</script>

<span class="basket-photo-strip" data-testid="basket-store-thumbnails">
  {#each items.slice(0, 3) as entry (entry.item.item_code)}
    <span class="basket-photo-strip-item"><ItemPhoto media={entry.item.image} itemName={entry.item.item} size="compact" /></span>
  {/each}
  {#if items.length > 3}<span class="basket-photo-overflow">+{items.length - 3}<span class="sr-only"> more priced items</span></span>{/if}
</span>
