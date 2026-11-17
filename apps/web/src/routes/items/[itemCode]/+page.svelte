<script lang="ts">
  import { navigating, page } from '$app/state';
  import BasketMark from '#lib/components/BasketMark.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import BasketNavigation from '#lib/components/BasketNavigation.svelte';
  import AddToBasket from '#lib/components/AddToBasket.svelte';
  import PriceHistory from '#lib/components/PriceHistory.svelte';
  import StorePrices from '#lib/components/StorePrices.svelte';
  import ForecastPanel from '#lib/components/ForecastPanel.svelte';
  import type { ItemScreenData } from '#lib/contracts.ts';
  import { formatDate, formatMoney, itemUrl } from '#lib/format.ts';

  let { data }: { data: ItemScreenData } = $props();
  const item = $derived(data.prices?.item ?? data.history?.item ?? data.forecast?.item);
  const title = $derived(data.itemCode === 1 ? 'Standard chicken' : item?.item ?? 'Catalogue item');
  const district = $derived(data.districts.find((place) => place.district_id === data.districtId));
  const lowest = $derived(data.prices?.prices[0]);
  const browseState = $derived({
    q: page.url.searchParams.get('q') ?? undefined,
    category: page.url.searchParams.get('category') ?? undefined,
    release_id: data.releaseId ?? page.url.searchParams.get('release_id') ?? undefined,
  });
  const retryUrl = $derived(itemUrl(data.itemCode, data.districtId, data.days,
    data.status ? data.asOf : page.url.searchParams.get('as_of') ?? '', browseState));
  const loading = $derived(navigating.to !== null);
</script>

<svelte:head>
  <title>{title} recorded prices in {district?.district ?? 'your district'} | Bakul</title>
  <meta name="description" content="Compare recorded grocery prices in Johor Bahru and Kinta. Explore dated store observations and price history with clear freshness and coverage." />
</svelte:head>

<a href="#main-content" class="skip-link">Skip to prices</a>
<header class="site-header">
  <div class="header-inner">
    <a class="brand" href="/" aria-label="Bakul home"><BasketMark /><span>Bakul<span class="brand-note">A clearer grocery shop.</span></span></a>
    <BasketNavigation />
  </div>
</header>

<main id="main-content" class="page-shell" aria-busy={loading}>
  {#if loading}<div class="loading-indicator" role="status">Updating recorded prices…</div>{/if}
  <div class="page-intro"><span class="intro-path"><a class="catalogue-back" href={data.catalogueUrl ?? '/'}>Back to items</a> / Recorded prices</span><span class="pilot-note">Johor Bahru &amp; Kinta pilot</span></div>
  <form method="GET" class="comparison-controls">
    <div><label for="district">Compare in</label>
      <select id="district" name="district" value={data.districtId}>
        {#each data.districts as place (place.district_id)}<option value={place.district_id}>{place.district}, {place.state}</option>{/each}
      </select>
    </div>
    <div><label for="comparison-date">Comparison date</label><input id="comparison-date" type="date" name="as_of" value={data.asOf} max={data.today} required /></div>
    <input type="hidden" name="days" value={data.days} />
    {#if browseState.q}<input type="hidden" name="q" value={browseState.q} />{/if}
    {#if browseState.category}<input type="hidden" name="category" value={browseState.category} />{/if}
    {#if browseState.release_id}<input type="hidden" name="release_id" value={browseState.release_id} />{/if}
    <button class="button primary" type="submit">Update comparison</button>
  </form>

  {#if data.invalidQuery}
    <div class="notice error-notice" role="alert"><h1>Check your comparison</h1><p>{data.invalidQuery}</p><a class="text-link" href="/items/1">Return to standard chicken</a></div>
  {:else if data.problems.status}
    <div class="notice error-notice" role="alert"><h1>Recorded prices are temporarily unavailable</h1><p>{data.problems.status}</p><a class="button primary" href={retryUrl} data-sveltekit-reload>Try again</a></div>
  {:else}
    {#if data.status?.status === 'stale'}
      <div class="notice freshness-notice" role="status"><strong>The source observations are older than three days.</strong><p>Latest recorded date: {formatDate(data.status.max_observed_on, true)}. Older values remain in history; unavailable prices do not enter current comparisons.</p></div>
    {/if}

    <section class={['product-overview', item && 'product-overview-with-photo']} aria-labelledby="item-heading">
      {#if item}<div class="detail-item-photo"><ItemPhoto media={item.image} itemName={item.item} size="detail" /></div>{/if}
      <div class="product-copy">
        <div class="product-category"><span class="category-icon" aria-hidden="true">{#if data.itemCode === 1}<svg width="24" height="24" viewBox="0 0 24 24" fill="none"><path d="M10.5 5.5C14 2 20.5 5 19.5 10C19 13 16.5 15.5 13.5 16L8 10.5C8.5 8.5 9 7 10.5 5.5Z" stroke="currentColor" stroke-width="1.7"/><path d="M8.5 11.5L5.5 15C2 14 1.5 17.5 4 18C3.5 20.5 7 21 7.5 18L11.5 15" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>{:else}<BasketMark size={25} />{/if}</span>Everyday essentials</div>
        <h1 id="item-heading" class={{ 'long-source-title': title.length > 26 }}>{title}</h1>
        {#if item}{#if item.item !== title}<p class="source-item">{item.item}</p>{/if}<p class="source-code">Code {item.item_code}</p><span class="unit-tag">Quoted unit: {item.unit}</span><div class="detail-basket-action"><AddToBasket {item} /></div>{/if}
        <p class="product-description">Compare the same item at recorded stores in <strong>{district?.district ?? 'your district'}</strong>. Every price comes with its observation date.</p>
        <p class="comparison-context">Compared as of <strong>{formatDate(data.asOf, true)}</strong>. Prices up to three calendar days old are eligible.</p>
      </div>

      {#if lowest && data.prices}
        <aside class="price-label" aria-label="Lowest eligible recorded price">
          <span class="price-label-title">Lowest recorded price</span>
          <div class="hero-price">{formatMoney(lowest.price)}</div>
          <span class="price-unit">per {data.prices.item.unit}</span>
          <div class="price-label-divider"></div>
          <p class="label-store">{lowest.premise}</p>
          <p class="label-date">Recorded {formatDate(lowest.observed_on, true)}</p>
          <a href="#store-prices">Compare {data.prices.total} recorded stores<svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 5V19M6 13L12 19L18 13" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></a>
        </aside>
      {:else}
        <aside class="price-label unavailable-label"><span class="price-label-title">Recorded price comparison</span><h2>{data.problems.prices ? 'Prices could not be loaded' : 'No fresh price available'}</h2><p>{data.problems.prices ?? 'No eligible store observation is available within three days of this comparison date.'}</p><a href="#price-history">Explore recorded history</a></aside>
      {/if}
    </section>

    <section id="price-history" class="content-section history-section" aria-labelledby="history-heading">
      <div class="section-heading"><div><h2 id="history-heading">Price history</h2><p>Daily recorded medians in {district?.district}.</p></div>
        <nav class="range-controls" aria-label="History window">
          {#each [7, 30] as days (days)}<a href={itemUrl(data.itemCode, data.districtId, days, data.asOf, browseState)} aria-current={data.days === days ? 'true' : undefined}>{days} days</a>{/each}
        </nav>
      </div>
      {#if data.history}
        {#key `${data.districtId}-${data.asOf}-${data.days}`}<PriceHistory history={data.history} />{/key}
      {:else}<div class="empty-state" role="status"><h3>History is temporarily unavailable</h3><p>{data.problems.history}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>Try again</a></div>{/if}
    </section>

    <ForecastPanel forecast={data.forecast} problem={data.problems.forecast} {loading} {retryUrl} />

    <section id="store-prices" class="content-section" aria-labelledby="stores-heading">
      <div class="section-heading"><div><h2 id="stores-heading">Recorded store prices</h2><p>Same item. Clear dates. Compare what has been observed.</p></div><span class="eligibility-note"><span aria-hidden="true"></span>Within three calendar days</span></div>
      {#if data.prices && data.prices.prices.length > 0}
        {#key `${data.districtId}-${data.asOf}`}<StorePrices prices={data.prices} />{/key}
      {:else}<div class="empty-state"><h3>{data.problems.prices ? 'Store prices could not be loaded' : 'No eligible store prices for this date'}</h3><p>{data.problems.prices ?? 'Try a different district or comparison date. Older recorded prices are still visible in the history above.'}</p>{#if data.problems.prices}<a class="button secondary" href={retryUrl} data-sveltekit-reload>Try again</a>{/if}</div>{/if}
      <p class="store-caveat">Recorded prices are observations, not live shelf prices. Stock, promotions and prices at the store may differ.</p>
    </section>
  {/if}

  <section id="about-data" class="about-section" aria-labelledby="about-heading">
    <div><h2 id="about-heading">Know what you’re comparing.</h2><p>Bakul uses PriceCatcher observations from KPDN and DOSM via data.gov.my. We match exact catalogue items and units, keep dates visible, and leave missing observations as gaps.</p>
      <a class="text-link" href="https://data.gov.my/data-catalogue/pricecatcher" target="_blank" rel="noreferrer">View the official data source<span class="sr-only"> (opens in a new tab)</span></a></div>
    <div class="method-notes"><h3>Dates before guesses</h3><p>Only validated observations within three calendar days of your comparison date enter store rankings. A district median describes the stores observed that day.</p><h3>Forecast evaluation</h3><p>Public predictions remain unavailable while evaluation and uncertainty checks are completed.</p></div>
  </section>
</main>

<footer class="site-footer"><div><span class="footer-brand"><BasketMark size={25} />Bakul</span><p>An independent grocery comparison project.</p></div><p>Source data: KPDN / DOSM, <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0<span class="sr-only"> (opens in a new tab)</span></a>.<br />Bakul’s transformations are independent.</p></footer>
