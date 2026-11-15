<script lang="ts">
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import type { Item } from '#lib/contracts.ts';
  let { item }: { item: Item } = $props();
  const basket = getBasketContext();
  let feedback = $state('');
  function add(): void {
    feedback = basket.add(item) ? `Added to basket. ${basket.notice ?? ''}` : basket.notice ?? 'Your basket is still loading.';
  }
</script>

<div class="add-basket-control">
  <button type="button" class="button secondary" disabled={!basket.ready} onclick={add} aria-label={`Add ${item.item} to basket`}>Add to basket</button>
  <p class="basket-feedback" role="status">{feedback}</p>
</div>
