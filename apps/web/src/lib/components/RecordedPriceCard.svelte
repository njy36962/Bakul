<script lang="ts">
  import ItemPhoto from './ItemPhoto.svelte';
  import StoreLogo from './StoreLogo.svelte';
  import type { ChatLanguage, RecordedPriceCard } from '#lib/chat-contracts.ts';
  import { formatDate, formatMoney } from '#lib/format.ts';
  import { languageTag, useLanguage } from '#lib/language.ts';

  let { card, replyLanguage }: { card: RecordedPriceCard; replyLanguage?: ChatLanguage } = $props();
  const { current } = useLanguage();

  const lang = $derived<ChatLanguage>(replyLanguage ?? current());
  const say = (en: string, ms: string) => (lang === 'ms' ? ms : en);
  const fmtDate = (value: string, includeYear = false) =>
    formatDate(value, includeYear, languageTag(lang));

  const primaryName = $derived(
    lang === 'en' && card.item.en_name ? card.item.en_name : card.item.item,
  );
  const showSourceName = $derived(
    lang === 'en' && Boolean(card.item.en_name) && card.item.en_name !== card.item.item,
  );
  const areaDisplay = $derived(
    card.district.is_state_area
      ? say(`All of ${card.district.state}`, `Seluruh ${card.district.state}`)
      : `${card.district.district}, ${card.district.state}`,
  );
  const quoteLabel = $derived(
    card.sort_mode === 'highest'
      ? say('Highest recorded price', 'Harga rekod tertinggi')
      : card.sort_mode === 'median'
        ? say('Median recorded price', 'Harga rekod median')
        : say('Lowest recorded price', 'Harga rekod terendah'),
  );
  const displayPrice = $derived(
    card.sort_mode === 'median' && card.median_price ? card.median_price : card.lowest_price,
  );
  const moreStoresLabel = $derived(
    card.sort_mode === 'highest'
      ? say(
          `Other highest stores (${card.other_lowest_offers.length})`,
          `Kedai tertinggi lain (${card.other_lowest_offers.length})`,
        )
      : say(
          `Other lowest stores (${card.other_lowest_offers.length})`,
          `Kedai terendah lain (${card.other_lowest_offers.length})`,
        ),
  );
</script>

<article
  class="recorded-price-card"
  data-testid="recorded-price-card"
  data-status={card.status}
  data-sort={card.sort_mode}
>
  <div class="rpc-identity">
    <div class="rpc-photo">
      <ItemPhoto media={card.item.image ?? null} itemName={primaryName} size="compact" />
    </div>
    <div class="rpc-meta">
      <h3 class="rpc-name">{primaryName}</h3>
      {#if showSourceName}
        <p class="rpc-source-name" lang="ms">{card.item.item}</p>
      {/if}
      <p class="rpc-facts">
        <span class="rpc-unit">{card.item.unit}</span>
        <span class="rpc-code">{say(`Code ${card.item.item_code}`, `Kod ${card.item.item_code}`)}</span>
        <span class="rpc-area">{areaDisplay}</span>
      </p>
      {#if card.used_default_area}
        <p class="rpc-default-area-note">
          {say(
            `Using your selected area (${card.district.district}). Mention another district or state to switch.`,
            `Menggunakan kawasan pilihan anda (${card.district.district}). Nyatakan daerah atau negeri lain untuk menukar.`,
          )}
        </p>
      {/if}
    </div>
  </div>

  {#if card.status === 'available' && displayPrice}
    <div class="rpc-quote rpc-quote-available">
      <span class="rpc-quote-label">{quoteLabel}</span>
      <div class="rpc-price-row">
        <strong class="rpc-price">{formatMoney(displayPrice, card.sort_mode === 'median')}</strong>
        <span class="rpc-price-unit">/ {card.item.unit}</span>
      </div>
      {#if card.premise && card.sort_mode !== 'median'}
        <div class="rpc-store">
          <StoreLogo chain={card.chain ?? null} />
          <div class="rpc-store-copy">
            <p class="rpc-store-name">{card.premise}</p>
            {#if card.address}
              <p class="rpc-store-address">{card.address}</p>
            {/if}
          </div>
        </div>
      {/if}
      <p class="rpc-observation">
        {#if card.observed_on}
          <span>
            {say('Observed', 'Direkod')}
            <time datetime={card.observed_on}>{fmtDate(card.observed_on, true)}</time>
          </span>
        {/if}
        <span>
          {say(
            `${card.fresh_premise_count} ${card.fresh_premise_count === 1 ? 'store' : 'stores'} within ${card.max_age_days} days`,
            `${card.fresh_premise_count} kedai dalam ${card.max_age_days} hari`,
          )}
        </span>
      </p>
    </div>
  {:else}
    <div class="rpc-quote rpc-quote-unavailable">
      <span class="rpc-quote-label">{say('No recent price', 'Tiada harga terkini')}</span>
      <p class="rpc-unavailable-copy">
        {say(
          `No store observation was recorded within ${card.max_age_days} days of ${fmtDate(card.as_of, true)}. Missing prices remain unknown.`,
          `Tiada rekod kedai dicatatkan dalam tempoh ${card.max_age_days} hari dari ${fmtDate(card.as_of, true)}. Harga yang tiada kekal tidak diketahui.`,
        )}
      </p>
      {#if card.has_older_history && card.latest_history_date}
        <p class="rpc-history-hint">
          {say(
            `Earlier observed median available (latest: ${fmtDate(card.latest_history_date, true)}${card.latest_history_median ? `, ${formatMoney(card.latest_history_median, true)}` : ''}).`,
            `Median rekod terdahulu tersedia (terkini: ${fmtDate(card.latest_history_date, true)}${card.latest_history_median ? `, ${formatMoney(card.latest_history_median, true)}` : ''}).`,
          )}
        </p>
      {/if}
    </div>
  {/if}

  {#if card.other_lowest_offers.length > 0}
    <details class="rpc-more-stores">
      <summary>{moreStoresLabel}</summary>
      <ul class="rpc-offer-list">
        {#each card.other_lowest_offers as offer (`${offer.premise_code}-${offer.observed_on}`)}
          <li>
            <div class="rpc-offer-store">
              <span class="rpc-offer-name">{offer.premise}</span>
              <span class="rpc-offer-date">{fmtDate(offer.observed_on, false)}</span>
            </div>
            <strong class="rpc-offer-price">{formatMoney(offer.price)}</strong>
          </li>
        {/each}
      </ul>
    </details>
  {/if}

  <div class="rpc-actions">
    <a class="button primary rpc-primary-link" href={card.item_url}>
      {say('View all stores', 'Lihat semua kedai')}
    </a>
    <a class="button secondary rpc-secondary-link" href={card.history_url}>
      {say('Price history', 'Sejarah harga')}
    </a>
  </div>
</article>

<style>
  .recorded-price-card {
    margin-top: var(--space-3);
    background: var(--paper);
    border: 1px solid var(--control-border);
    border-radius: 0;
  }

  .rpc-identity {
    display: grid;
    grid-template-columns: 3.5rem minmax(0, 1fr);
    gap: var(--space-3);
    align-items: start;
    padding: var(--space-3);
  }

  .rpc-photo {
    width: 3.5rem;
    min-width: 0;
  }

  .rpc-photo :global(.item-photo-frame) {
    aspect-ratio: 1;
    border-color: var(--line);
    background: var(--paper);
  }

  .rpc-meta {
    min-width: 0;
    display: grid;
    gap: var(--space-1);
  }

  .rpc-name {
    font-size: var(--text-base);
    font-weight: var(--weight-strong);
    line-height: 1.25;
    color: var(--brand-green);
    overflow-wrap: anywhere;
  }

  .rpc-source-name {
    font-size: var(--text-xs);
    color: var(--muted);
    line-height: 1.4;
    overflow-wrap: anywhere;
  }

  .rpc-facts {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-2);
    font-size: var(--text-xs);
    color: var(--muted);
    line-height: 1.4;
  }

  .rpc-unit {
    color: var(--brand-green);
    font-weight: var(--weight-strong);
  }

  .rpc-code {
    font-variant-numeric: tabular-nums;
  }

  .rpc-default-area-note {
    margin-top: var(--space-1);
    font-size: var(--text-xs);
    color: var(--muted);
    line-height: 1.45;
  }

  .rpc-quote {
    padding: var(--space-3) var(--space-4);
    border-top: 1px solid var(--line);
  }

  .rpc-quote-available {
    background: var(--brand-yellow);
    color: var(--brand-green);
    border-top-color: var(--control-border);
  }

  .rpc-quote-unavailable {
    background: var(--surface-selected);
    color: var(--ink);
  }

  .rpc-quote-label {
    display: block;
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    margin-bottom: var(--space-1);
  }

  .rpc-price-row {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-1) var(--space-2);
  }

  .rpc-price {
    font-size: var(--text-4xl);
    font-weight: var(--weight-price);
    line-height: 1.08;
    letter-spacing: -0.035em;
    font-variant-numeric: tabular-nums;
  }

  .rpc-price-unit {
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  .rpc-store {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-2);
    align-items: center;
    margin-top: var(--space-3);
  }

  .rpc-store :global(.store-logo-badge) {
    background: var(--paper);
    border-radius: var(--radius-md);
    padding: var(--space-05);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 2.25rem;
    min-height: 2.25rem;
  }

  .rpc-store :global(.store-logo-badge img) {
    height: 26px;
    width: auto;
    object-fit: contain;
  }

  .rpc-store-copy {
    min-width: 0;
  }

  .rpc-store-name {
    font-size: var(--text-sm);
    font-weight: var(--weight-price);
    line-height: 1.35;
    overflow-wrap: anywhere;
  }

  .rpc-store-address {
    font-size: var(--text-xs);
    line-height: 1.4;
    overflow-wrap: anywhere;
    margin-top: var(--space-05);
  }

  .rpc-observation {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-3);
    margin-top: var(--space-2);
    font-size: var(--text-xs);
    font-weight: var(--weight-medium);
    font-variant-numeric: tabular-nums;
  }

  .rpc-unavailable-copy,
  .rpc-history-hint {
    font-size: var(--text-sm);
    line-height: 1.5;
    color: var(--ink);
  }

  .rpc-history-hint {
    margin-top: var(--space-2);
    font-size: var(--text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .rpc-more-stores {
    border-top: 1px solid var(--line);
    padding: 0 var(--space-3);
  }

  .rpc-more-stores > summary {
    min-height: var(--tap-target);
    display: flex;
    align-items: center;
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    color: var(--brand-green);
  }

  .rpc-offer-list {
    margin: 0;
    padding: 0 0 var(--space-2);
    list-style: none;
    display: grid;
    gap: var(--space-2);
  }

  .rpc-offer-list > li {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: var(--space-3);
    padding-top: var(--space-2);
    border-top: 1px solid var(--line);
  }

  .rpc-offer-store {
    min-width: 0;
    display: grid;
    gap: var(--space-05);
  }

  .rpc-offer-name {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    color: var(--ink);
    overflow-wrap: anywhere;
  }

  .rpc-offer-date {
    font-size: var(--text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .rpc-offer-price {
    font-size: var(--text-base);
    font-weight: var(--weight-price);
    color: var(--brand-green);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .rpc-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    padding: var(--space-3);
    border-top: 1px solid var(--line);
    background: var(--paper);
  }

  .rpc-actions > a {
    flex: 1 1 9.5rem;
    min-height: var(--tap-target);
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
  }

  @media (min-width: 651px) {
    .rpc-identity {
      grid-template-columns: 4.5rem minmax(0, 1fr);
      padding: var(--space-4);
    }

    .rpc-photo {
      width: 4.5rem;
    }

    .rpc-price {
      font-size: var(--text-5xl);
    }

    .rpc-actions > a {
      flex: 0 1 auto;
      padding: var(--space-2) var(--space-4);
    }
  }
</style>
