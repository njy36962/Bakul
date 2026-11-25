<script lang="ts">
  import type { Prices } from '#lib/contracts.ts';
  import StoreLogo from '#lib/components/StoreLogo.svelte';
  import StoreLogoCredits from '#lib/components/StoreLogoCredits.svelte';
  import { formatMoney } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date } = useLanguage();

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
    <span class="store-toggle-label">{t("Find or sort stores", "Cari atau susun kedai")}</span>
    <span aria-hidden="true">{count} {t(count === 1 ? 'store' : 'stores', 'kedai')}</span>
  </summary>
  <div class="store-tools">
    <div class="search-field">
      <label for="store-search">{t("Find a store", "Cari kedai")}</label>
      <div class="search-input">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" stroke="currentColor" stroke-width="1.8"/><path d="M16 16L21 21" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
        <input id="store-search" type="search" bind:value={search} placeholder={t('Store name or address', 'Nama atau alamat kedai')} autocomplete="off" />
      </div>
    </div>
    <div class="sort-field"><label for="store-sort">{t("Sort by", "Susun mengikut")}</label>
      <select id="store-sort" bind:value={sort}>
        <option value="price">{t("Lowest recorded price", "Rekod harga terendah")}</option><option value="recent">{t("Most recently recorded", "Tarikh rekod terkini")}</option><option value="name">{t("Store name", "Nama kedai")}</option>
      </select>
    </div>
  </div>
</details>
{#if prices.prices.length < prices.total}
  <p class="chart-note">{t(`This list covers the ${prices.prices.length} lowest-priced stores out of ${prices.total} with recent prices.`, `Senarai ini meliputi ${prices.prices.length} kedai dengan harga terendah daripada ${prices.total} kedai dengan harga terkini.`)}</p>
{/if}
<p class="store-results sr-only" role="status">{count} {t(count === 1 ? 'store' : 'stores', 'kedai')}{#if search.trim()} {t(count === 1 ? 'matches your search' : 'match your search', 'sepadan dengan carian anda')}{/if}</p>

{#if filtered.length === 0}
  <div class="empty-state"><h3>{t("No stores match your search", "Tiada kedai sepadan dengan carian anda")}</h3><p>{t("Try a different store name or clear the search.", "Cuba nama kedai yang lain atau kosongkan carian.")}</p>
    <button class="button secondary" onclick={() => search = ''}>{t("Clear search", "Kosongkan carian")}</button></div>
{:else}
  <div class="store-table-wrap">
    <table class="store-table">
      <caption class="sr-only">{t(`Recorded store prices for ${name(prices.item)}, quoted unit ${prices.item.unit}, compared as of ${date(prices.as_of, true)}`, `Rekod harga kedai bagi ${name(prices.item)}, unit ${prices.item.unit}, setakat ${date(prices.as_of, true)}`)}</caption>
      <thead><tr><th scope="col">{t("Store", "Kedai")}</th><th scope="col" class="recorded-column">{t("Recorded on", "Tarikh rekod")}</th><th scope="col" class="price-column">{t("Price", "Harga")}</th></tr></thead>
      <tbody>
        {#each visible as store (store.premise_code)}
          <tr data-testid="store-price-row">
            <th scope="row"><div class="store-identity">
              <StoreLogo chain={store.chain} />
              <span class="store-name">{store.premise}</span>
              <time class="mobile-observed" datetime={store.observed_on}><span class="sr-only">{t('Recorded', 'Direkod pada')} </span>{date(store.observed_on)}</time>
              {#if store.address}
                <details class="store-address">
                  <summary aria-label={t(`Address for ${store.premise}`, `Alamat ${store.premise}`)}>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                    {t('Address', 'Alamat')}
                  </summary>
                  <p>{store.address}</p>
                </details>
              {/if}
            </div>
            </th>
            <td class="recorded-column"><time datetime={store.observed_on}>{date(store.observed_on)}</time></td>
            <td class="price-column"><span class="store-price">{formatMoney(store.price)}</span><span class="store-price-unit">{t('per', 'bagi')} {prices.item.unit}</span></td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if filtered.length > 8}
    <div class="store-pagination"><span>{t(`Showing ${visible.length} of ${filtered.length} stores`, `Memaparkan ${visible.length} daripada ${filtered.length} kedai`)}</span>
      <button class="button secondary" onclick={() => showAll = !showAll}>
        {showAll ? t('Show fewer stores', 'Kurangkan paparan kedai') : t(`Show all ${filtered.length} stores`, `Tunjukkan semua ${filtered.length} kedai`)}
      </button>
    </div>
  {/if}
{/if}

<StoreLogoCredits chains={visible.map((store) => store.chain)} />
