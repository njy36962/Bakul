<script lang="ts">
  import type { BasketStore } from '#lib/contracts.ts';
  let { directions }: { directions: BasketStore['directions'] } = $props();
</script>
{#if directions}<div class="store-directions"><span>Directions</span><a href={directions.google_maps} target="_blank" rel="noreferrer">Google Maps<span class="sr-only"> (opens in a new tab)</span></a><a href={directions.waze} target="_blank" rel="noreferrer">Waze<span class="sr-only"> (opens in a new tab)</span></a></div>{/if}
