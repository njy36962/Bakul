<script lang="ts">
  import { beforeNavigate, goto } from '$app/navigation';
  import { navigating, page } from '$app/state';
  import { onDestroy, onMount } from 'svelte';
  import BasketMark from '#lib/components/BasketMark.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import BasketNavigation from '#lib/components/BasketNavigation.svelte';
  import AddToBasket from '#lib/components/AddToBasket.svelte';
  import type { CatalogueItem, CatalogueScreenData } from '#lib/contracts.ts';
  import { catalogueUrl, formatDate, formatMoney, itemUrl } from '#lib/format.ts';

  let { data }: { data: CatalogueScreenData } = $props();
  type FilterDraft = { q: string; category: string; district: string; as_of: string };
  let searchTimer: ReturnType<typeof setTimeout> | undefined;
  let draftFilters = $state<FilterDraft | null>(null);
  let searchPending = $state(false);
  let enhanced = $state(false);
  let creditsOpen = $state(false);
  let intentGeneration = 0;
  let disposed = false;
  const displayedFilters = $derived(draftFilters ?? {
    q: data.q, category: data.category, district: data.districtId, as_of: data.asOf,
  });
  const loading = $derived(navigating.to !== null || searchPending);
  const districts = $derived(data.locations?.districts ?? data.status?.districts ?? []);
  const district = $derived(districts.find((place) => place.district_id === data.districtId));
  const categories = $derived(data.catalogue?.categories ?? []);
  const photoCredits = $derived((data.catalogue?.items ?? [])
    .flatMap((item) => item.image ? [item.image] : [])
    .filter((asset, index, assets) => assets.findIndex((candidate) => candidate.asset_id === asset.asset_id) === index));
  const retryUrl = $derived(catalogueUrl({
    district: data.districtId,
    as_of: data.status ? data.asOf : page.url.searchParams.get('as_of') ?? '',
    q: data.q, category: data.category,
  }));
  const clearUrl = $derived(catalogueUrl({ district: data.districtId, as_of: data.asOf }));
  const nextUrl = $derived(data.catalogue?.next_cursor ? catalogueUrl({
    district: data.districtId, as_of: data.asOf, q: data.q, category: data.category,
    cursor: data.catalogue.next_cursor, release_id: data.catalogue.release_id,
  }) : null);

  function readFilters(form: HTMLFormElement): FilterDraft {
    const fields = new FormData(form);
    return {
      district: String(fields.get('district') ?? ''), as_of: String(fields.get('as_of') ?? ''),
      q: String(fields.get('q') ?? ''), category: String(fields.get('category') ?? ''),
    };
  }

  function searchChanged(event: Event): void {
    const field = event.currentTarget;
    if (!(field instanceof HTMLInputElement) || !field.form) return;
    const filters = readFilters(field.form);
    clearTimeout(searchTimer);
    draftFilters = filters;
    searchPending = true;
    const generation = ++intentGeneration;
    const destination = catalogueUrl(filters);
    searchTimer = setTimeout(() => {
      navigateIntent(destination, generation, true);
    }, 300);
  }

  function navigateIntent(destination: string, generation: number, replaceState = false): void {
    void goto(destination, { replace: replaceState, reset: false }).then(() => {
      if (!disposed && generation === intentGeneration) {
        draftFilters = null;
        searchPending = false;
      }
    }).catch(() => {
      if (!disposed && generation === intentGeneration) window.location.assign(destination);
    });
  }

  function cancelSearchIntent(): void {
    clearTimeout(searchTimer);
    ++intentGeneration;
    draftFilters = null;
    searchPending = false;
  }

  function filterChanged(event: Event): void {
    const field = event.currentTarget;
    if (!(field instanceof HTMLSelectElement || field instanceof HTMLInputElement) || !field.form) return;
    const filters = readFilters(field.form);
    clearTimeout(searchTimer);
    draftFilters = filters;
    searchPending = true;
    navigateIntent(catalogueUrl(filters), ++intentGeneration);
  }

  function submitSearch(event: SubmitEvent): void {
    if (!(event.currentTarget instanceof HTMLFormElement)) return;
    const filters = readFilters(event.currentTarget);
    event.preventDefault();
    clearTimeout(searchTimer);
    draftFilters = filters;
    searchPending = true;
    navigateIntent(catalogueUrl(filters), ++intentGeneration);
  }

  function detailUrl(item: CatalogueItem): string {
    return itemUrl(item.item_code, data.districtId, 30, data.asOf, {
      q: data.q, category: data.category, release_id: data.catalogue?.release_id,
    });
  }

  beforeNavigate(({ type }) => { if (type !== 'goto') cancelSearchIntent(); });
  onMount(() => { enhanced = true; });
  onDestroy(() => { disposed = true; ++intentGeneration; clearTimeout(searchTimer); });
</script>

<svelte:head>
  <title>Find an item | Bakul</title>
  <meta name="description" content="Find an exact PriceCatcher grocery item, choose Johor Bahru or Kinta, and compare dated store prices and history." />
</svelte:head>

<a href="#catalogue-results" class="skip-link">Skip to items</a>
<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="/" aria-label="Bakul home" onclick={cancelSearchIntent}><BasketMark /><span>Bakul<span class="brand-note">A clearer grocery shop.</span></span></a>
    <BasketNavigation />
  </div>
</header>

<main class="page-shell catalogue-shell" aria-busy={loading}>
  <div class="page-intro"><span class="intro-path">Recorded grocery prices</span><span class="pilot-note">Johor Bahru &amp; Kinta pilot</span></div>
  <div class="catalogue-heading"><h1>Find an item</h1><p>Search the 25 pilot items and compare recorded prices in your district.</p></div>

  <form method="GET" action="/" class="catalogue-search-panel" data-enhanced={enhanced} onsubmit={submitSearch}>
    <div class="catalogue-search-row">
      <div class="catalogue-search-field"><label for="item-search">Item name or code</label>
        <div class="catalogue-search-input"><svg width="21" height="21" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" stroke="currentColor" stroke-width="1.8"/><path d="M16 16L21 21" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          <input id="item-search" name="q" type="search" value={displayedFilters.q} oninput={searchChanged} placeholder="Search the source name or item code" maxlength="120" autocomplete="off" aria-describedby="search-examples" />
        </div>
      </div>
      <button type="submit" class="button primary catalogue-search-button">Search items</button>
    </div>
    <p id="search-examples" class="catalogue-search-examples">Try
      {#each ['ayam', 'tomato', '1110'] as example (example)}<a href={catalogueUrl({ district: displayedFilters.district, as_of: displayedFilters.as_of, q: example, category: displayedFilters.category })} onclick={cancelSearchIntent}>{example}</a>{/each}.
      Names and units follow the source catalogue.
    </p>
    <div class="catalogue-filters">
      <div><label for="catalogue-district">Compare in</label><select id="catalogue-district" name="district" value={displayedFilters.district} onchange={filterChanged} disabled={districts.length === 0}>
        {#if districts.length === 0}<option value="">Districts temporarily unavailable</option>{/if}
        {#each districts as place (place.district_id)}<option value={place.district_id}>{place.district}, {place.state}</option>{/each}
      </select></div>
      <div><label for="catalogue-date">Comparison date</label><input id="catalogue-date" type="date" name="as_of" value={displayedFilters.as_of} max={data.today} required onchange={filterChanged} /></div>
      <div><label for="catalogue-category">Category</label><select id="catalogue-category" name="category" value={displayedFilters.category} onchange={filterChanged}>
        <option value="">All categories</option>
        {#each categories as category (category.category)}<option value={category.category}>{category.category} ({category.total})</option>{/each}
      </select></div>
    </div>
  </form>

  {#if loading}<div class="loading-indicator catalogue-loading" role="status">Updating recorded items…</div>{/if}

  {#if searchPending}
    <div id="catalogue-results" class="catalogue-results-placeholder" aria-hidden="true"></div>
  {:else if data.invalidQuery}
    <section id="catalogue-results" class="notice error-notice" role="alert" aria-labelledby="catalogue-error-heading"><h2 id="catalogue-error-heading">Check your item search</h2><p>{data.invalidQuery}</p><a class="button secondary" href="/">Reset search and filters</a></section>
  {:else if data.problem}
    <section id="catalogue-results" class="notice error-notice" role="alert" aria-labelledby="catalogue-error-heading"><h2 id="catalogue-error-heading">Items are temporarily unavailable</h2><p>{data.problem}</p><a class="button primary" href={retryUrl} data-sveltekit-reload>Try again</a></section>
  {:else if data.catalogue}
    {#if data.status?.status === 'stale'}
      <div class="notice freshness-notice" role="status"><strong>The source observations are older than three days.</strong><p>Latest recorded date: {formatDate(data.status.max_observed_on, true)}. Items remain available to explore, but stale prices do not enter fresh comparisons.</p></div>
    {/if}

    <section id="catalogue-results" class="catalogue-results-section" aria-labelledby="catalogue-results-heading">
      <div class="catalogue-results-heading"><div><h2 id="catalogue-results-heading">{data.catalogue.total} exact {data.catalogue.total === 1 ? 'item' : 'items'}{data.q || data.category ? ' found' : ' in the pilot'}</h2>
        <p>{district?.district ?? data.catalogue.district.district}, compared as of <strong>{formatDate(data.asOf, true)}</strong>.</p></div>
        {#if data.q || data.category}<a class="text-link" href={clearUrl}>Clear search and category</a>{/if}
      </div>
      <p class="catalogue-coverage-note">Lowest recorded prices use observations up to {data.catalogue.max_age_days} calendar days old. Open an item to see its stores, dates and history.</p>
      <div class="catalogue-photo-context"><p>Illustrative photos do not verify origin, variety, grade, size or pack count. Use the source description and quoted unit.</p>
        {#if photoCredits.length > 0}<a href="#image-credits" class="text-link" onclick={() => creditsOpen = true}>Photo credits</a>{/if}
      </div>

      {#if data.catalogue.items.length === 0}
        <div class="content-section empty-state catalogue-empty"><h3>No exact items match these filters</h3><p>Try a source name such as ayam or tomato, enter an item code, or choose another category.</p><a class="button secondary" href={clearUrl}>Show all pilot items</a></div>
      {:else}
        <ul class="catalogue-list" aria-label="Exact catalogue items">
          {#each data.catalogue.items as item (item.item_code)}
            <li><a class="catalogue-item" href={detailUrl(item)} data-testid="catalogue-item">
              <div class="catalogue-item-identity"><ItemPhoto media={item.image} itemName={item.item} /><div class="catalogue-item-copy"><h3>{item.item}</h3><div class="catalogue-item-meta"><span>Code {item.item_code}</span><span>Quoted unit: {item.unit}</span></div><p>{item.item_category}</p></div></div>
              <div class="catalogue-item-comparison">
                {#if item.status === 'available' && item.lowest_price !== null}
                  <span class="catalogue-price-label">Lowest recorded</span><strong class="catalogue-price">{formatMoney(item.lowest_price)}</strong><span class="catalogue-quote-unit">per {item.unit}</span>
                  <span class="catalogue-fresh-count">{item.fresh_premise_count} {item.fresh_premise_count === 1 ? 'store' : 'stores'} within {data.catalogue.max_age_days} days</span>
                {:else}<strong class="catalogue-unavailable">No fresh observations</strong><span class="catalogue-history-link">Open recorded history</span>{/if}
                {#if item.last_observed_on}<span class="catalogue-last-observed">Latest item observation: {formatDate(item.last_observed_on)}</span>{/if}
              </div>
            </a><div class="catalogue-basket-action"><AddToBasket {item} /></div></li>
          {/each}
        </ul>
        {#if data.backUrl || nextUrl}
          <nav class="catalogue-pagination" aria-label="Item pages">
            <div>{#if data.backUrl}<a class="button secondary" href={data.backUrl} onclick={cancelSearchIntent}>First page</a>{/if}</div>
            <span>{data.catalogue.items.length} {data.catalogue.items.length === 1 ? 'item' : 'items'} on this page</span>
            <div>{#if nextUrl}<a class="button primary" href={nextUrl} onclick={cancelSearchIntent}>Next page</a>{/if}</div>
          </nav>
        {/if}
        {#if photoCredits.length > 0}
          <details id="image-credits" class="image-credits" bind:open={creditsOpen}>
            <summary>Photo credits <span>{photoCredits.length} {photoCredits.length === 1 ? 'image' : 'images'} on this page</span></summary>
            <p>These credits apply to the images associated with the items currently displayed above.</p>
            <ul>{#each photoCredits as media (media.asset_id)}
              <li><strong>{media.title}</strong><span>By {media.author}.</span>
                <a href={media.source_url} target="_blank" rel="noreferrer">Photo source<span class="sr-only"> (opens in a new tab)</span></a>
                <a href={media.license_url} target="_blank" rel="noreferrer">{media.license_name}<span class="sr-only"> (opens in a new tab)</span></a>
                <span>{media.changes}</span>
              </li>
            {/each}</ul>
          </details>
        {/if}
      {/if}
    </section>
  {/if}

  <section id="catalogue-about" class="about-section catalogue-about" aria-labelledby="catalogue-about-heading">
    <div><h2 id="catalogue-about-heading">Exact items make clearer comparisons.</h2><p>Brands, grades and pack sizes can change a price. Bakul keeps the original item code, description and quoted unit together so different products are not silently substituted.</p><a class="text-link" href="https://data.gov.my/data-catalogue/pricecatcher" target="_blank" rel="noreferrer">View the official data source<span class="sr-only"> (opens in a new tab)</span></a></div>
    <div class="method-notes"><h3>Recorded prices, with dates</h3><p>These are validated PriceCatcher observations from KPDN and DOSM. Prices and stock at the store may differ. A missing observation is unknown, never RM0.</p><h3>History is still useful when prices are missing</h3><p>Items without a fresh store price stay discoverable. Open the item to inspect its dated observations and coverage gaps.</p></div>
  </section>
</main>

<footer class="site-footer"><div><span class="footer-brand"><BasketMark size={25} />Bakul</span><p>An independent grocery comparison project.</p></div><p>Source data: KPDN / DOSM, <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0<span class="sr-only"> (opens in a new tab)</span></a>.<br />Bakul’s transformations are independent.</p></footer>
