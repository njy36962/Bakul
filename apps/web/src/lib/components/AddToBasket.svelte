<script lang="ts">
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import type { Item } from '#lib/contracts.ts';
  let { item }: { item: Item } = $props();
  const basket = getBasketContext();
  let message = $state('');
  let announcement = $state('');
  let failed = $state(false);
  const confirmation = $derived(!failed && basket.lastAdd?.itemCode === item.item_code ? basket.lastAdd : null);

  function add(event: MouseEvent): void {
    const added = basket.add(item, event.detail > 0);
    failed = !added;
    message = basket.notice ?? (added ? '' : 'Your basket is still loading.');
    const line = added ? basket.lines.find((entry) => entry.item_code === item.item_code) : undefined;
    announcement = line ? `Added to basket. Quantity ${Number(line.quantity)}. ${message}`.trim() : message;
  }
</script>

<div class="add-basket-control">
  <button type="button" class="button secondary" disabled={!basket.ready} onclick={add} aria-label={`Add ${item.item} to basket`}
    data-confirmed={confirmation?.active === true} data-pointer-feedback={confirmation?.pointer === true}>
    <span class="add-basket-label" aria-hidden="true">Add to basket</span>
    <span class="add-basket-confirmation" aria-hidden="true">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4 4L19 6" /></svg>
      Added
    </span>
  </button>
  <p class="sr-only" role="status">{announcement}</p>
  {#if message}<p class="basket-feedback" aria-hidden="true">{message}</p>{/if}
</div>
