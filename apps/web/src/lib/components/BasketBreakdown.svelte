<script lang="ts">
  import type { BasketComparison } from '#lib/contracts.ts';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import StoreLogo from '#lib/components/StoreLogo.svelte';
  import { formatMoney } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date } = useLanguage();
  let { lines, items }: {
    lines: BasketComparison['multi_store']['lines'] | BasketComparison['complete_stores'][number]['lines'];
    items: BasketComparison['items'];
  } = $props();
</script>

<ul class="basket-breakdown">
  {#each lines as line (line.item_code)}
    {@const requested = items.find((entry) => entry.item.item_code === line.item_code)}
    {@const label = requested ? name(requested.item) : `${t('Item', 'Barang')} ${line.item_code}`}
    <li>
      <div class="basket-breakdown-identity"><ItemPhoto media={requested?.item.image} itemName={label} size="compact" /><div class="basket-breakdown-copy"><strong>{label}</strong><p>{requested?.quantity} × {requested?.item.unit}</p>
        {#if 'premise' in line && line.premise}<p class="basket-selected-store"><StoreLogo chain={'chain' in line ? line.chain : null} /><span>{line.premise}</span></p>{/if}
        {#if line.observed_on}<p>{t('Recorded', 'Direkod pada')} {date(line.observed_on, true)} · {line.age_days} {t(line.age_days === 1 ? 'day old' : 'days old', 'hari lalu')}</p>{:else}<p>{t('No eligible observation', 'Tiada rekod harga yang layak')}</p>{/if}
      </div></div>
      <div class="basket-line-price">{#if line.line_total !== null}<strong>{formatMoney(line.line_total)}</strong><span>{formatMoney(line.unit_price!)} {t('per', 'bagi')} {requested?.item.unit}</span>{:else}<strong>{t('Unknown', 'Tidak diketahui')}</strong>{/if}</div>
    </li>
  {/each}
</ul>
