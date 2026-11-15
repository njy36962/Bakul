<script lang="ts">
  import type { BasketComparison } from '#lib/contracts.ts';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import StoreLogo from '#lib/components/StoreLogo.svelte';
  import { formatDate, formatMoney } from '#lib/format.ts';
  let { lines, items }: {
    lines: BasketComparison['multi_store']['lines'] | BasketComparison['complete_stores'][number]['lines'];
    items: BasketComparison['items'];
  } = $props();
</script>

<ul class="basket-breakdown">
  {#each lines as line (line.item_code)}
    {@const requested = items.find((entry) => entry.item.item_code === line.item_code)}
    <li>
      <div class="basket-breakdown-identity"><ItemPhoto media={requested?.item.image} itemName={requested?.item.item ?? `Item ${line.item_code}`} size="compact" /><div class="basket-breakdown-copy"><strong>{requested?.item.item ?? `Item ${line.item_code}`}</strong><p>Code {line.item_code} · {requested?.quantity} × {requested?.item.unit}</p>
        {#if 'premise' in line && line.premise}<p class="basket-selected-store"><StoreLogo chain={'chain' in line ? line.chain : null} /><span>{line.premise}</span></p>{/if}
        {#if line.observed_on}<p>Recorded {formatDate(line.observed_on, true)} · {line.age_days} {line.age_days === 1 ? 'day' : 'days'} old</p>{:else}<p>No eligible observation</p>{/if}
      </div></div>
      <div class="basket-line-price">{#if line.line_total !== null}<strong>{formatMoney(line.line_total)}</strong><span>{formatMoney(line.unit_price!)} per quoted unit</span>{:else}<strong>Unknown</strong>{/if}</div>
    </li>
  {/each}
</ul>
