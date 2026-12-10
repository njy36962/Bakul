<script lang="ts">
  import ItemPhoto from './ItemPhoto.svelte';
  import type { CategoryItemSummary, CategoryListCard, ChatLanguage } from '#lib/chat-contracts.ts';
  import { formatDate, formatMoney } from '#lib/format.ts';
  import { languageTag, useLanguage } from '#lib/language.ts';

  let { card, replyLanguage }: { card: CategoryListCard; replyLanguage?: ChatLanguage } = $props();
  const { current } = useLanguage();

  const lang = $derived<ChatLanguage>(replyLanguage ?? current());
  const say = (en: string, ms: string) => (lang === 'ms' ? ms : en);
  const fmtDate = (value: string) => formatDate(value, false, languageTag(lang));

  const titleLabel = $derived(lang === 'ms' ? card.category_code : card.category_en);
  const areaDisplay = $derived(
    card.district.is_state_area
      ? say(`All of ${card.district.state}`, `Seluruh ${card.district.state}`)
      : `${card.district.district}, ${card.district.state}`,
  );

  const visibleItems = $derived(card.items.slice(0, 8));
  const extraItems = $derived(card.items.slice(8));

  function itemName(row: CategoryItemSummary): string {
    return lang === 'en' && row.en_name ? row.en_name : row.item;
  }
</script>

<article class="category-list-card" data-testid="category-list-card">
  <header class="clc-header">
    <div>
      <span class="clc-badge">{titleLabel}</span>
      <p class="clc-scope">
        {areaDisplay} ·
        {say(
          `${card.available_count} of ${card.total_items} items with fresh prices`,
          `${card.available_count} daripada ${card.total_items} barang ada rekod terkini`,
        )}
      </p>
    </div>
  </header>

  <ul class="clc-rows">
    {#each visibleItems as row (row.item_code)}
      <li>
        <a class="clc-row" href={row.item_url}>
          <span class="clc-photo">
            <ItemPhoto media={row.image ?? null} itemName={itemName(row)} size="compact" />
          </span>
          <span class="clc-info">
            <span class="clc-item-name">{itemName(row)}</span>
            <span class="clc-item-meta">
              <span class="clc-unit">{row.unit}</span>
              {#if row.last_observed_on}
                <span>{fmtDate(row.last_observed_on)}</span>
              {/if}
            </span>
          </span>
          <span class={['clc-price-col', row.status === 'available' && 'clc-price-available']}>
            {#if row.status === 'available' && row.lowest_price}
              <strong>{formatMoney(row.lowest_price)}</strong>
              <span class="clc-stores">
                {say(
                  `${row.fresh_premise_count} ${row.fresh_premise_count === 1 ? 'store' : 'stores'}`,
                  `${row.fresh_premise_count} kedai`,
                )}
              </span>
            {:else}
              <span class="clc-unavailable">{say('No recent price', 'Tiada harga terkini')}</span>
            {/if}
          </span>
        </a>
      </li>
    {/each}
  </ul>

  {#if extraItems.length > 0}
    <details class="clc-more">
      <summary>
        {say(
          `Show ${extraItems.length} more items`,
          `Lihat ${extraItems.length} lagi barang`,
        )}
      </summary>
      <ul class="clc-rows clc-rows-extra">
        {#each extraItems as row (row.item_code)}
          <li>
            <a class="clc-row" href={row.item_url}>
              <span class="clc-photo">
                <ItemPhoto media={row.image ?? null} itemName={itemName(row)} size="compact" />
              </span>
              <span class="clc-info">
                <span class="clc-item-name">{itemName(row)}</span>
                <span class="clc-item-meta">
                  <span class="clc-unit">{row.unit}</span>
                  {#if row.last_observed_on}
                    <span>{fmtDate(row.last_observed_on)}</span>
                  {/if}
                </span>
              </span>
              <span class={['clc-price-col', row.status === 'available' && 'clc-price-available']}>
                {#if row.status === 'available' && row.lowest_price}
                  <strong>{formatMoney(row.lowest_price)}</strong>
                  <span class="clc-stores">
                    {say(
                      `${row.fresh_premise_count} ${row.fresh_premise_count === 1 ? 'store' : 'stores'}`,
                      `${row.fresh_premise_count} kedai`,
                    )}
                  </span>
                {:else}
                  <span class="clc-unavailable">{say('No recent price', 'Tiada harga terkini')}</span>
                {/if}
              </span>
            </a>
          </li>
        {/each}
      </ul>
    </details>
  {/if}

  <div class="clc-actions">
    <a class="button primary" href={card.browse_url}>
      {say('Open full category in Browse', 'Buka kategori penuh di Cari barang')}
    </a>
  </div>
</article>

<style>
  .category-list-card {
    margin-top: var(--space-3);
    background: var(--paper);
    border: 1px solid var(--control-border);
    border-radius: 0;
  }

  .clc-header {
    padding: var(--space-3);
    border-bottom: 2px solid var(--brand-yellow);
    background: var(--paper);
  }

  .clc-badge {
    display: inline-block;
    padding: var(--space-05) var(--space-2);
    background: var(--brand-yellow);
    color: var(--brand-green);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  .clc-scope {
    margin-top: var(--space-2);
    font-size: var(--text-xs);
    color: var(--muted);
    line-height: 1.45;
    font-variant-numeric: tabular-nums;
  }

  .clc-rows {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .clc-rows > li {
    border-bottom: 1px solid var(--line);
  }

  .clc-row {
    display: grid;
    grid-template-columns: 2.75rem minmax(0, 1fr) auto;
    gap: var(--space-2);
    align-items: center;
    min-height: 3.5rem;
    padding: var(--space-2) var(--space-3);
    text-decoration: none;
    transition: background-color 120ms var(--ease-out);
  }

  @media (hover: hover) and (pointer: fine) {
    .clc-row:hover {
      background: var(--surface-selected);
    }
  }

  .clc-row:active {
    background: var(--surface-selected);
  }

  .clc-photo {
    width: 2.75rem;
    min-width: 0;
  }

  .clc-photo :global(.item-photo-frame) {
    aspect-ratio: 1;
    border-color: var(--line);
    background: var(--paper);
  }

  .clc-info {
    min-width: 0;
    display: grid;
    gap: var(--space-05);
  }

  .clc-item-name {
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
    line-height: 1.3;
    overflow-wrap: anywhere;
  }

  .clc-item-meta {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-2);
    font-size: var(--text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .clc-unit {
    font-weight: var(--weight-strong);
    color: var(--ink);
  }

  .clc-price-col {
    display: grid;
    justify-items: end;
    text-align: right;
    padding: var(--space-1) var(--space-2);
    background: var(--canvas);
    color: var(--muted);
    min-width: 5.5rem;
  }

  .clc-price-available {
    background: var(--brand-yellow);
    color: var(--brand-green);
  }

  .clc-price-col strong {
    font-size: var(--text-base);
    font-weight: var(--weight-price);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    white-space: nowrap;
  }

  .clc-stores {
    font-size: var(--text-xs);
    font-weight: var(--weight-medium);
    font-variant-numeric: tabular-nums;
  }

  .clc-unavailable {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    line-height: 1.25;
  }

  .clc-more {
    border-bottom: 1px solid var(--line);
  }

  .clc-more > summary {
    min-height: var(--tap-target);
    display: flex;
    align-items: center;
    padding-inline: var(--space-3);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
  }

  .clc-rows-extra > li:last-child {
    border-bottom: 0;
  }

  .clc-actions {
    padding: var(--space-3);
    background: var(--paper);
  }

  .clc-actions > a {
    width: 100%;
    min-height: var(--tap-target);
    font-size: var(--text-sm);
  }

  @media (min-width: 651px) {
    .clc-header {
      padding: var(--space-4);
    }

    .clc-row {
      padding: var(--space-2) var(--space-4);
    }

    .clc-actions > a {
      width: auto;
    }
  }
</style>
