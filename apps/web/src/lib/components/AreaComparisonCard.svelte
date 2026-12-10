<script lang="ts">
  import ItemPhoto from './ItemPhoto.svelte';
  import type { AreaComparisonCard, ChatLanguage } from '#lib/chat-contracts.ts';
  import { formatDate, formatMoney } from '#lib/format.ts';
  import { languageTag, useLanguage } from '#lib/language.ts';

  let { card, replyLanguage }: { card: AreaComparisonCard; replyLanguage?: ChatLanguage } = $props();
  const { current } = useLanguage();

  const lang = $derived<ChatLanguage>(replyLanguage ?? current());
  const say = (en: string, ms: string) => (lang === 'ms' ? ms : en);
  const fmtDate = (value: string) => formatDate(value, false, languageTag(lang));

  const primaryName = $derived(
    lang === 'en' && card.item.en_name ? card.item.en_name : card.item.item,
  );
  const showSourceName = $derived(
    lang === 'en' && Boolean(card.item.en_name) && card.item.en_name !== card.item.item,
  );
  const bestLabel = $derived(
    card.sort_mode === 'highest'
      ? say('Highest', 'Tertinggi')
      : say('Lowest', 'Terendah'),
  );
</script>

<article class="area-comparison-card" data-testid="area-comparison-card">
  <header class="ac-header">
    <div class="ac-photo">
      <ItemPhoto media={card.item.image ?? null} itemName={primaryName} size="compact" />
    </div>
    <div class="ac-meta">
      <h3 class="ac-name">{primaryName}</h3>
      {#if showSourceName}
        <p class="ac-source-name" lang="ms">{card.item.item}</p>
      {/if}
      <p class="ac-facts">
        <span class="ac-unit">{card.item.unit}</span>
        <span>{say(`Code ${card.item.item_code}`, `Kod ${card.item.item_code}`)}</span>
        <span>{card.scope_label}</span>
      </p>
    </div>
  </header>

  <ul class="ac-rows">
    {#each card.rows as row (row.district.district_id)}
      {@const isBest = row.status === 'available' && row.district.district_id === card.best_district_id}
      <li class={['ac-row', isBest && 'ac-row-best']}>
        <div class="ac-area-col">
          <div class="ac-area-head">
            <strong class="ac-district">
              {row.district.is_state_area
                ? say(`All of ${row.district.state}`, `Seluruh ${row.district.state}`)
                : row.district.district}
            </strong>
            {#if isBest}
              <span class="ac-win-tag">{bestLabel}</span>
            {/if}
          </div>
          {#if row.status === 'available' && row.premise}
            <p class="ac-premise">{row.premise}</p>
            <p class="ac-obs">
              {#if row.observed_on}
                <span>{fmtDate(row.observed_on)}</span>
              {/if}
              <span>
                {say(
                  `${row.fresh_premise_count} ${row.fresh_premise_count === 1 ? 'store' : 'stores'}`,
                  `${row.fresh_premise_count} kedai`,
                )}
              </span>
            </p>
          {:else}
            <p class="ac-obs">
              {say(
                `No recorded price within ${card.max_age_days} days`,
                `Tiada rekod harga dalam ${card.max_age_days} hari`,
              )}
            </p>
          {/if}
        </div>

        <div class="ac-price-col">
          {#if row.status === 'available' && row.price}
            <strong class="ac-price">{formatMoney(row.price)}</strong>
          {:else}
            <span class="ac-no-price">{say('No recent price', 'Tiada harga terkini')}</span>
          {/if}
          <a class="text-link ac-store-link" href={row.item_url}>
            {say('View stores', 'Lihat kedai')}
          </a>
        </div>
      </li>
    {/each}
  </ul>
</article>

<style>
  .area-comparison-card {
    margin-top: var(--space-3);
    background: var(--paper);
    border: 1px solid var(--control-border);
    border-radius: 0;
  }

  .ac-header {
    display: grid;
    grid-template-columns: 3.25rem minmax(0, 1fr);
    gap: var(--space-3);
    align-items: start;
    padding: var(--space-3);
    border-bottom: 1px solid var(--line);
  }

  .ac-photo {
    width: 3.25rem;
    min-width: 0;
  }

  .ac-photo :global(.item-photo-frame) {
    aspect-ratio: 1;
    border-color: var(--line);
    background: var(--paper);
  }

  .ac-meta {
    min-width: 0;
    display: grid;
    gap: var(--space-05);
  }

  .ac-name {
    font-size: var(--text-base);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
    line-height: 1.25;
    overflow-wrap: anywhere;
  }

  .ac-source-name {
    font-size: var(--text-xs);
    color: var(--muted);
    overflow-wrap: anywhere;
  }

  .ac-facts {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-2);
    font-size: var(--text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .ac-unit {
    font-weight: var(--weight-strong);
    color: var(--brand-green);
  }

  .ac-rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .ac-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: var(--space-3);
    align-items: center;
    padding: var(--space-3);
    border-bottom: 1px solid var(--line);
  }

  .ac-row:last-child {
    border-bottom: 0;
  }

  .ac-row-best {
    background: var(--brand-yellow);
    color: var(--brand-green);
  }

  .ac-area-col {
    min-width: 0;
    display: grid;
    gap: var(--space-05);
  }

  .ac-area-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .ac-district {
    font-size: var(--text-sm);
    font-weight: var(--weight-price);
    color: var(--brand-green);
    overflow-wrap: anywhere;
  }

  .ac-win-tag {
    display: inline-block;
    padding: 0.0625rem var(--space-15);
    background: var(--brand-green);
    color: var(--paper);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .ac-premise {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    line-height: 1.35;
    overflow-wrap: anywhere;
  }

  .ac-obs {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-2);
    font-size: var(--text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .ac-row-best .ac-obs {
    color: var(--brand-green);
  }

  .ac-price-col {
    display: grid;
    justify-items: end;
    text-align: right;
    gap: var(--space-05);
  }

  .ac-price {
    font-size: var(--text-xl);
    font-weight: var(--weight-price);
    color: var(--brand-green);
    letter-spacing: -0.03em;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .ac-no-price {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    color: var(--muted);
  }

  .ac-store-link {
    display: inline-flex;
    align-items: center;
    min-height: var(--tap-target);
    font-size: var(--text-xs);
    white-space: nowrap;
  }

  @media (min-width: 651px) {
    .ac-header,
    .ac-row {
      padding: var(--space-3) var(--space-4);
    }

    .ac-price {
      font-size: var(--text-2xl);
    }
  }
</style>
