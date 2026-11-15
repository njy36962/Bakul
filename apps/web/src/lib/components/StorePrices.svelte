<script lang="ts">
  import type { Prices } from '#lib/contracts.ts';
  import { formatDate, formatMoney } from '#lib/format.ts';

  let { prices }: { prices: Prices } = $props();
  let search = $state('');
  let sort = $state('price');
  let showAll = $state(false);
  const filtered = $derived.by(() => {
    const needle = search.trim().toLocaleLowerCase('en-MY');
    const rows = prices.prices.filter((store) =>
      `${store.premise} ${store.address ?? ''}`.toLocaleLowerCase('en-MY').includes(needle));
    return rows.sort((a, b) => {
      if (sort === 'recent' && a.observed_on !== b.observed_on) return b.observed_on.localeCompare(a.observed_on);
      if (sort === 'name') return a.premise.localeCompare(b.premise) || a.premise_code - b.premise_code;
      return Number(a.price) - Number(b.price) || a.premise_code - b.premise_code;
    });
  });
  const visible = $derived(showAll ? filtered : filtered.slice(0, 8));
</script>

<div class="store-tools">
  <div class="search-field">
    <label for="store-search">Find a store</label>
    <div class="search-input">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" stroke="currentColor" stroke-width="1.8"/><path d="M16 16L21 21" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
      <input id="store-search" type="search" bind:value={search} placeholder="Store name or address" autocomplete="off" />
    </div>
  </div>
  <div class="sort-field"><label for="store-sort">Sort by</label>
    <select id="store-sort" bind:value={sort}>
      <option value="price">Lowest recorded price</option><option value="recent">Most recently recorded</option><option value="name">Store name</option>
    </select>
  </div>
</div>

<p class="store-results" aria-live="polite">
  {#if search.trim()}{filtered.length} {filtered.length === 1 ? 'store matches' : 'stores match'} your search.
  {:else}{prices.total} stores have an eligible recorded price.{/if}
</p>

{#if filtered.length === 0}
  <div class="empty-state"><h3>No stores match your search</h3><p>Try a different store name or clear the search.</p>
    <button class="button secondary" onclick={() => search = ''}>Clear search</button></div>
{:else}
  <div class="store-table-wrap">
    <table class="store-table">
      <caption class="sr-only">Recorded store prices for {prices.item.item}, quoted unit {prices.item.unit}, compared as of {formatDate(prices.as_of, true)}</caption>
      <thead><tr><th scope="col">Store</th><th scope="col" class="recorded-column">Recorded on</th><th scope="col" class="price-column">Price / {prices.item.unit}</th></tr></thead>
      <tbody>
        {#each visible as store (store.premise_code)}
          <tr data-testid="store-price-row">
            <th scope="row"><span class="store-identity"><span class="storefront-mark" aria-hidden="true"><svg width="25" height="25" viewBox="0 0 28 28" fill="none"><path d="M5 11.5V24H23V11.5M4 11.5L6.5 4H21.5L24 11.5M4 11.5C4 13 6.5 14 8 11.5C9.5 14 12.5 14 14 11.5C15.5 14 18.5 14 20 11.5C21.5 14 24 13 24 11.5M11 24V17H17V24" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span><span class="store-name">{store.premise}</span></span>
              {#if store.address}<span class="store-address">{store.address}</span>{/if}
              <span class="mobile-observed">Recorded {formatDate(store.observed_on)} · {store.age_days === 0 ? 'same day' : `${store.age_days} ${store.age_days === 1 ? 'day' : 'days'} old`}</span>
            </th>
            <td class="recorded-column"><time datetime={store.observed_on}>{formatDate(store.observed_on)}</time>
              <span class="age-label">{store.age_days === 0 ? 'Same day' : `${store.age_days} ${store.age_days === 1 ? 'day' : 'days'} old`}</span></td>
            <td class="price-column"><span class="store-price">{formatMoney(store.price)}</span><span class="mobile-price-unit">per {prices.item.unit}</span></td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if filtered.length > 8}
    <div class="store-pagination"><span>Showing {visible.length} of {filtered.length} stores</span>
      <button class="button secondary" onclick={() => showAll = !showAll}>
        {showAll ? 'Show fewer stores' : `Show all ${filtered.length} stores`}
      </button>
    </div>
  {/if}
{/if}
