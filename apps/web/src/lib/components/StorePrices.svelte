<script lang="ts">
  import type { Prices } from '#lib/contracts.ts';
  import StoreLogo from '#lib/components/StoreLogo.svelte';
  import StoreLogoCredits from '#lib/components/StoreLogoCredits.svelte';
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
  const count = $derived(search.trim() ? filtered.length : prices.total);
</script>

<details class="shop-settings store-settings">
  <summary>
    <span class="store-toggle-label">Find or sort stores</span>
    <span aria-hidden="true">{count} {count === 1 ? 'store' : 'stores'}</span>
  </summary>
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
</details>
<p class="store-results sr-only" role="status">{count} {count === 1 ? 'store' : 'stores'}{#if search.trim()} {count === 1 ? 'matches' : 'match'} your search{/if}</p>

{#if filtered.length === 0}
  <div class="empty-state"><h3>No stores match your search</h3><p>Try a different store name or clear the search.</p>
    <button class="button secondary" onclick={() => search = ''}>Clear search</button></div>
{:else}
  <div class="store-table-wrap">
    <table class="store-table">
      <caption class="sr-only">Recorded store prices for {prices.item.item}, quoted unit {prices.item.unit}, compared as of {formatDate(prices.as_of, true)}</caption>
      <thead><tr><th scope="col">Store</th><th scope="col" class="recorded-column">Recorded on</th><th scope="col" class="price-column">Price</th></tr></thead>
      <tbody>
        {#each visible as store (store.premise_code)}
          <tr data-testid="store-price-row">
            <th scope="row"><div class="store-identity">
              <StoreLogo chain={store.chain} />
              <span class="store-name">{store.premise}</span>
              <time class="mobile-observed" datetime={store.observed_on}><span class="sr-only">Recorded </span>{formatDate(store.observed_on)}</time>
              {#if store.address}
                <details class="store-address">
                  <summary aria-label={`Address for ${store.premise}`}>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                    Address
                  </summary>
                  <p>{store.address}</p>
                </details>
              {/if}
            </div>
            </th>
            <td class="recorded-column"><time datetime={store.observed_on}>{formatDate(store.observed_on)}</time></td>
            <td class="price-column"><span class="store-price">{formatMoney(store.price)}</span><span class="store-price-unit">per {prices.item.unit}</span></td>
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

<StoreLogoCredits chains={visible.map((store) => store.chain)} />
