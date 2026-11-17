<script lang="ts">
  import { navigating, page } from '$app/state';
  import { onDestroy, onMount } from 'svelte';
  import BasketMark from '#lib/components/BasketMark.svelte';
  import BasketNavigation from '#lib/components/BasketNavigation.svelte';
  import BasketBreakdown from '#lib/components/BasketBreakdown.svelte';
  import BasketPhotoStrip from '#lib/components/BasketPhotoStrip.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import StoreLogo from '#lib/components/StoreLogo.svelte';
  import StoreLogoCredits from '#lib/components/StoreLogoCredits.svelte';
  import NearbyStores from '#lib/components/NearbyStores.svelte';
  import StoreDirections from '#lib/components/StoreDirections.svelte';
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import { basketComparisonSchema, type BasketComparison, type CatalogueScreenData, type Item, type NearbyRequest } from '#lib/contracts.ts';
  import { contextNavigationUrl, formatDate, formatMoney } from '#lib/format.ts';

  let { data }: { data: CatalogueScreenData } = $props();
  const basket = getBasketContext();
  let enhanced = $state(false);
  let drafts = $state<Record<number, string>>({});
  let draftErrors = $state<Record<number, string>>({});
  let draftRevision = $state(0);
  let filterDraftKey = $state<string | null>(null);
  let nearbyState = $state<{ context: string; enabled: boolean; origin: NearbyRequest | null; pending: boolean } | null>(null);
  let nearbyRevision = $state(0);
  let responseState = $state<{ key: string; value: BasketComparison } | null>(null);
  let failureState = $state<{ key: string; message: string } | null>(null);
  let activeKey = $state<string | null>(null);
  let generation = 0;
  let controller: AbortController | null = null;
  const districts = $derived(data.locations?.districts ?? data.status?.districts ?? []);
  const releaseId = $derived(data.catalogue?.release_id ?? null);
  const browseUrl = $derived(contextNavigationUrl('/', page.url.searchParams));
  const identities = $derived(basket.lines.map((line) => {
    const item = data.catalogue?.items.find((candidate) => candidate.item_code === line.item_code);
    return { line, item, changed: !item || item.item !== line.item || item.unit !== line.unit };
  }));
  const identityProblem = $derived(identities.some((entry) => entry.changed));
  const hasDraftError = $derived(basket.lines.some((line) => Boolean(draftErrors[line.item_code])));
  const comparisonContext = $derived(JSON.stringify([data.districtId, data.asOf, releaseId, filterDraftKey]));
  const nearby = $derived(nearbyState?.context === comparisonContext ? nearbyState : null);
  const contextKey = $derived(JSON.stringify([data.districtId, data.asOf, releaseId, basket.revision, draftRevision, nearbyRevision]));
  const result = $derived(responseState?.key === contextKey ? responseState.value : null);
  const photoCredits = $derived([
    ...identities.flatMap((entry) => !entry.changed && entry.item?.image ? [entry.item.image] : []),
    ...(result?.items ?? []).flatMap((entry) => entry.item.image ? [entry.item.image] : []),
  ].filter((asset, index, assets) => assets.findIndex((candidate) => candidate.asset_id === asset.asset_id) === index));
  const problem = $derived(failureState?.key === contextKey ? failureState.message : null);
  const pending = $derived(activeKey === contextKey);
  const filtersUnapplied = $derived(filterDraftKey !== null && filterDraftKey !== JSON.stringify([data.districtId, data.asOf]));
  const canCompare = $derived(basket.ready && basket.lines.length > 0 && !identityProblem && !hasDraftError && !filtersUnapplied &&
    !data.problem && !data.invalidQuery && releaseId !== null && navigating.to === null &&
    (!nearby?.enabled || Boolean(nearby.origin) && !nearby.pending));
  const retryUrl = $derived('/basket?' + new URLSearchParams({ district: data.districtId,
    ...(data.status || page.url.searchParams.has('as_of') ? { as_of: page.url.searchParams.get('as_of') ?? data.asOf } : {}) }));

  function invalidate(): void {
    ++generation;
    controller?.abort();
    controller = null;
    responseState = null;
    failureState = null;
    activeKey = null;
  }

  $effect(() => { contextKey; ++generation; controller?.abort(); controller = null; });
  onMount(() => { enhanced = true; });
  onDestroy(() => { ++generation; controller?.abort(); });

  function contextChanged(event: Event): void {
    if (!(event.currentTarget instanceof HTMLFormElement)) return;
    const fields = new FormData(event.currentTarget);
    filterDraftKey = JSON.stringify([fields.get('district'), fields.get('as_of')]);
    invalidate();
  }

  function nearbyChanged(state: { enabled: boolean; origin: NearbyRequest | null; pending: boolean }): void {
    invalidate(); nearbyRevision++;
    nearbyState = {context: comparisonContext, ...state};
  }

  function recordedDates(lines: BasketComparison['complete_stores'][number]['lines']): string {
    const dates = lines.flatMap((line) => line.observed_on ? [line.observed_on] : []).sort();
    if (!dates.length) return 'No eligible observations';
    return dates[0] === dates[dates.length - 1] ? `Recorded ${formatDate(dates[0], true)}` :
      `Recorded ${formatDate(dates[0])}–${formatDate(dates[dates.length - 1], true)}`;
  }

  function quantityChanged(code: number, item: Item | undefined, event: Event): void {
    if (!(event.currentTarget instanceof HTMLInputElement)) return;
    const quantity = event.currentTarget.value;
    invalidate();
    draftRevision++;
    drafts[code] = quantity;
    const rule = item?.quantity_rule ?? { min: '1', max: '100', step: '1', reviewed: false };
    const value = Number(quantity);
    if (!/^\d+(?:\.\d{1,2})?$/.test(quantity) || value < Number(rule.min) || value > Number(rule.max) ||
      Math.abs(value / Number(rule.step) - Math.round(value / Number(rule.step))) > 0.000001) {
      draftErrors[code] = `Use ${rule.min} to ${rule.max}, in steps of ${rule.step} quoted units.`;
      return;
    }
    draftErrors[code] = basket.update(code, quantity) ? '' : basket.notice ?? 'Check this quantity.';
  }

  function remove(code: number): void {
    invalidate();
    delete drafts[code];
    delete draftErrors[code];
    basket.remove(code);
  }

  async function compare(limit = 25): Promise<void> {
    if (!canCompare) return;
    invalidate();
    const requestGeneration = generation;
    const requestKey = contextKey;
    const requestController = new AbortController();
    controller = requestController;
    activeKey = requestKey;
    try {
      const response = await fetch('/basket/compare', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: requestController.signal,
        body: JSON.stringify({ district: data.districtId, as_of: data.asOf, release_id: releaseId, limit,
          ...(nearby?.enabled && nearby.origin ? {nearby: nearby.origin} : {}),
          items: basket.lines.map((line) => ({ item_code: line.item_code, quantity: line.quantity,
            expected_item: line.item, expected_unit: line.unit })) }),
      });
      const body: unknown = await response.json();
      if (!response.ok) {
        const apiError = typeof body === 'object' && body !== null && 'error' in body ? body.error : null;
        const message = typeof apiError === 'object' && apiError !== null && 'message' in apiError ? apiError.message : null;
        const detail = typeof body === 'object' && body !== null && 'detail' in body ? body.detail : null;
        throw new Error(typeof message === 'string' ? message : typeof detail === 'string' ? detail : 'The comparison could not be completed. Check quantities and try again.');
      }
      const parsed = basketComparisonSchema.safeParse(body);
      if (!parsed.success) throw new Error('The comparison response could not be verified. Please try again.');
      if (requestGeneration === generation && requestKey === contextKey) responseState = { key: requestKey, value: parsed.data };
    } catch (error) {
      if (requestGeneration === generation && requestKey === contextKey && !requestController.signal.aborted)
        failureState = { key: requestKey, message: error instanceof Error ? error.message : 'The comparison could not be loaded. Please try again.' };
    } finally {
      if (requestGeneration === generation) { activeKey = null; controller = null; }
    }
  }
</script>

<svelte:head><title>My basket | Bakul</title><meta name="description" content="Save exact grocery items and quantities, then compare complete and partial recorded store estimates." /></svelte:head>
<a href="#basket-content" class="skip-link">Skip to basket</a>
<header class="site-header"><div class="header-inner"><a class="brand" href="/" aria-label="Bakul home"><BasketMark /><span>Bakul<span class="brand-note">A clearer grocery shop.</span></span></a><BasketNavigation /></div></header>

<main id="basket-content" class="page-shell basket-shell">
  <div class="basket-heading"><h1>My basket</h1><p>Choose quantities of the exact quoted units. Compare dated estimates for your whole list.</p></div>
  <form method="GET" action="/basket" class="comparison-controls basket-context-controls" data-enhanced={enhanced} oninput={contextChanged} onsubmit={invalidate}>
    <div><label for="basket-district">Compare in</label><select id="basket-district" name="district" value={data.districtId} disabled={districts.length === 0}>
      {#if districts.length === 0}<option value="">Districts temporarily unavailable</option>{/if}
      {#each districts as district (district.district_id)}<option value={district.district_id}>{district.district}, {district.state}</option>{/each}
    </select></div>
    <div><label for="basket-date">Comparison date</label><input id="basket-date" name="as_of" type="date" value={data.asOf} max={data.today} required /></div>
    {#if releaseId}<input type="hidden" name="release_id" value={releaseId} />{/if}
    <button class="button secondary" type="submit">Update comparison</button>
  </form>
  {#if data.invalidQuery}<div class="notice error-notice" role="alert"><h2>Check the comparison filters</h2><p>{data.invalidQuery}</p><a class="button secondary" href="/basket">Reset filters</a></div>
  {:else if data.problem}<div class="notice error-notice" role="alert"><h2>Item data is temporarily unavailable</h2><p>{data.problem}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>Try again</a></div>{/if}
  {#if data.status?.status === 'stale'}<div class="notice freshness-notice" role="status"><strong>Source observations are older than three days.</strong><p>Latest recorded date: {formatDate(data.status.max_observed_on, true)}. Nearby locations do not make stale prices eligible; missing basket prices remain unknown.</p></div>{/if}
  {#if basket.notice}<p class="basket-storage-notice" role="status">{basket.notice}</p>{/if}
  <noscript><div class="notice"><p>Enable JavaScript to save and compare a basket in this browser. You can still browse recorded item prices.</p><a href={browseUrl} class="text-link">Browse items</a></div></noscript>

  {#if !basket.ready}<p class="basket-loading" role="status">Loading your saved basket…</p>
  {:else if basket.lines.length === 0}<section class="basket-empty content-section"><BasketMark size={48} /><h2>Your basket is ready to fill</h2><p>Add exact items from Browse. Your list stays in this browser; prices are checked when you compare.</p><a class="button primary" href={browseUrl}>Browse items</a></section>
  {:else}
    <section class="basket-editor" aria-labelledby="basket-items-heading"><div class="basket-section-heading"><h2 id="basket-items-heading">{basket.lines.length} {basket.lines.length === 1 ? 'exact item' : 'exact items'}</h2><a href={browseUrl} class="text-link">Add more items</a></div>
      <ul class="basket-lines">
        {#each identities as entry (entry.line.item_code)}
          {@const rule = entry.item?.quantity_rule ?? { min: '1', max: '100', step: '1', reviewed: false }}
          <li><div class="basket-saved-identity"><div class="basket-editor-photo" data-testid="basket-editor-photo"><ItemPhoto media={!entry.changed ? entry.item?.image : null} itemName={entry.line.item} size="compact" /></div><div class="basket-saved-copy"><h3>{entry.line.item}</h3><p>Code {entry.line.item_code} · Quoted unit: <strong>{entry.line.unit}</strong></p>
            {#if entry.changed && data.catalogue}<p class="basket-validation">This saved identity is missing or changed in this release. Remove it and add the current exact item from Browse.</p>{/if}
          </div></div>
          <div class="basket-quantity"><label for={`quantity-${entry.line.item_code}`}>Quantity of {entry.line.unit}</label><input id={`quantity-${entry.line.item_code}`} type="text" inputmode="decimal" value={drafts[entry.line.item_code] ?? entry.line.quantity} oninput={(event) => quantityChanged(entry.line.item_code, entry.item, event)} aria-invalid={Boolean(draftErrors[entry.line.item_code])} aria-describedby={`quantity-note-${entry.line.item_code}`} /><p id={`quantity-note-${entry.line.item_code}`}>{draftErrors[entry.line.item_code] || `2 means 2 × ${entry.line.unit}; use ${rule.min}–${rule.max}.${rule.step === '1' ? ' Whole counts only.' : ` Steps of ${rule.step}.`}`}</p></div>
          <button type="button" class="button secondary basket-remove" onclick={() => remove(entry.line.item_code)} aria-label={`Remove ${entry.line.item}`}>Remove</button></li>
        {/each}
      </ul>
      {#key comparisonContext}<NearbyStores district={data.districtId} {releaseId} onchange={nearbyChanged} />{/key}
      <div class="basket-compare-action"><button class="button primary" type="button" disabled={!canCompare || pending} onclick={() => compare()}>{pending ? 'Comparing recorded prices…' : 'Compare recorded prices'}</button><p>As of {formatDate(data.asOf, true)}. Only observations within three calendar days are eligible.</p></div>
      {#if identityProblem && data.catalogue}<p class="basket-validation" role="alert">Resolve the saved item identities above before comparing.</p>{/if}
      {#if hasDraftError}<p class="basket-validation" role="alert">Check the highlighted quantities before comparing.</p>{/if}
      {#if filtersUnapplied}<p class="basket-validation" role="status">Choose Update comparison to apply the district and date above.</p>{/if}
    </section>
    {#if pending}<p class="loading-indicator" role="status">Checking complete and partial store coverage…</p>{/if}
    {#if problem}<div class="notice error-notice" role="alert"><h2>Comparison could not be completed</h2><p>{problem}</p><button type="button" class="button secondary" onclick={() => compare()} disabled={!canCompare}>Try comparison again</button></div>{/if}
  {/if}

  {#if result}
    <section class="basket-results" aria-labelledby="basket-results-heading" aria-live="polite"><h2 id="basket-results-heading">Recorded basket estimates</h2><p class="basket-results-context">{result.district.district} · {formatDate(result.as_of, true)} · observations up to {result.max_age_days} days old.</p>
      {#if result.nearby}<div class="nearby-result-coverage"><p><strong>{result.nearby.within_radius_count} reviewed {result.nearby.within_radius_count === 1 ? 'store' : 'stores'} within {result.nearby.radius_km} km</strong> in {result.district.district}. {result.nearby.excluded_location_count} district stores have no eligible reviewed location; {result.nearby.outside_radius_count} reviewed {result.nearby.outside_radius_count === 1 ? 'store is' : 'stores are'} outside the radius.</p>
        {#if result.nearby.within_radius_count === 0}<p>No reviewed stores are inside this radius. Choose a larger radius, another starting point, or turn Nearby stores off.</p>{/if}
        {#if !result.nearby.navigation_available}<p>Directions are available only for today's comparison against the active data release.</p>{/if}
        <p>Distances are straight-line estimates, not driving distance or time.</p></div>{/if}
      <section class="basket-result-section" aria-labelledby="complete-heading"><h3 id="complete-heading">Complete store estimates <span>({result.complete_count})</span></h3><p>Every requested item has an eligible recorded price. Ranked by full basket total.</p>
        {#if result.complete_stores.length === 0}<div class="basket-no-coverage">No store has a fresh observation for every item. Partial coverage is listed separately below.</div>{/if}
        {#each result.complete_stores as store (store.premise_code)}
          <details class="basket-store"><summary class="basket-branded-summary">
            <span class="basket-store-heading"><strong>{store.premise}</strong><span>{store.covered_count} of {result.items.length} items covered</span></span>
            <span class="basket-store-brand"><StoreLogo chain={store.chain} /></span>
            <span class="basket-store-observations">{recordedDates(store.lines)}</span>
            {#if store.distance_km !== null}<span class="basket-store-distance">{store.distance_km.toFixed(2)} km away · straight line</span>{/if}
            <BasketPhotoStrip items={result.items} />
            <strong class="basket-store-total">{formatMoney(store.total!)}</strong>
            <span class="basket-store-disclosure"><span class="sr-only">View breakdown</span></span>
          </summary><div class="basket-store-details"><p>{store.address ?? 'Address not supplied'}{store.premise_type ? ` · ${store.premise_type}` : ''}</p><StoreDirections directions={store.directions} /><BasketBreakdown lines={store.lines} items={result.items} /></div></details>
        {/each}
      </section>
      <section class="basket-result-section" aria-labelledby="partial-heading"><h3 id="partial-heading">Stores with missing items <span>({result.partial_count})</span></h3><p>Listed by coverage. These subtotals cannot be compared with a complete basket total.</p>
        {#if result.partial_stores.length === 0}<p class="basket-no-coverage">No partially covered stores.</p>{/if}
        {#each result.partial_stores as store (store.premise_code)}
          <details class="basket-store basket-partial"><summary class="basket-branded-summary">
            <span class="basket-store-heading"><strong>{store.premise}</strong><span>{store.covered_count} of {result.items.length} items covered · Incomplete</span></span>
            <span class="basket-store-brand"><StoreLogo chain={store.chain} /></span>
            <span class="basket-store-observations">{recordedDates(store.lines)}</span>
            {#if store.distance_km !== null}<span class="basket-store-distance">{store.distance_km.toFixed(2)} km away · straight line</span>{/if}
            <BasketPhotoStrip items={result.items} />
            <span class="basket-store-total"><small>Subtotal only</small>{store.subtotal !== null ? formatMoney(store.subtotal) : 'Unknown'}</span>
            <span class="basket-store-disclosure"><span class="sr-only">View breakdown</span></span>
          </summary><div class="basket-store-details"><p>{store.address ?? 'Address not supplied'}</p><StoreDirections directions={store.directions} /><p class="basket-missing"><strong>Missing:</strong> {store.missing_item_codes.map((code) => result?.items.find((entry) => entry.item.item_code === code)?.item.item ?? `Item ${code}`).join(', ')}</p><BasketBreakdown lines={store.lines} items={result.items} /></div></details>
        {/each}
      </section>
      {#if result.has_more_complete || result.has_more_partial}<div class="basket-more"><p>Showing up to {result.limit} stores per group.</p><button type="button" class="button secondary" onclick={() => compare(result!.limit < 50 ? 50 : 100)} disabled={pending || result.limit >= 100}>Show more stores</button></div>{/if}
      <p class="basket-results-context">{result.unavailable_count} {result.unavailable_count === 1 ? 'store has' : 'stores have'} no eligible observations for this basket.</p>
      <section class="basket-theory" aria-labelledby="theory-heading"><h3 id="theory-heading">Item-by-item minimum</h3><p>A theoretical estimate using each item's cheapest eligible observation across stores. It excludes stock availability, travel, delivery fees and unrecorded promotions.</p>
        {#if result.multi_store.status === 'complete'}<p class="basket-theory-amount"><strong>{formatMoney(result.multi_store.total!)}</strong><span>across {result.multi_store.store_count} {result.multi_store.store_count === 1 ? 'store' : 'stores'}</span></p>
        {:else if result.multi_store.status === 'partial'}<p class="basket-theory-amount"><strong>{result.multi_store.subtotal !== null ? formatMoney(result.multi_store.subtotal) : 'Unknown'}</strong><span>Subtotal only · {result.multi_store.covered_count} of {result.items.length} items covered</span></p><p>Missing observations prevent a complete theoretical total.</p>
        {:else}<p class="basket-no-coverage">No eligible observations are available for this basket. The total is unknown.</p>{/if}
        <details class="basket-theory-details"><summary>Selected stores, item prices and dates</summary><BasketBreakdown lines={result.multi_store.lines} items={result.items} /></details>
      </section>
      <StoreLogoCredits id="basket-store-logo-credits" chains={[
        ...result.complete_stores.map((store) => store.chain),
        ...result.partial_stores.map((store) => store.chain),
        ...result.multi_store.lines.map((line) => line.chain),
      ]} />
    </section>
  {/if}
  {#if basket.ready && basket.lines.length > 0}
    <div class="basket-photo-note"><p>Illustrative photos do not verify origin, variety, grade, size or pack count. Use the exact source description and quoted unit.</p>
      {#if photoCredits.length > 0}<details id="basket-photo-credits" class="image-credits basket-photo-credits"><summary>Photo credits <span>{photoCredits.length} {photoCredits.length === 1 ? 'image' : 'images'}</span></summary><p>Credits for photos associated with the matched basket items and current comparison.</p><ul>
        {#each photoCredits as media (media.asset_id)}<li><strong>{media.title}</strong><span>By {media.author}.</span><a href={media.source_url} target="_blank" rel="noreferrer">Photo source<span class="sr-only"> (opens in a new tab)</span></a><a href={media.license_url} target="_blank" rel="noreferrer">{media.license_name}<span class="sr-only"> (opens in a new tab)</span></a><span>{media.changes}</span></li>{/each}
      </ul></details>{/if}
    </div>
  {/if}
  <p class="basket-method-note">Estimates use recorded observations, not live shelf prices or a stock guarantee. Each item line is rounded to sen before totals are added. Your saved basket contains identities and quantities only; prices are fetched again for each comparison.</p>
</main>
<footer class="site-footer"><div><span class="footer-brand"><BasketMark size={25} />Bakul</span><p>An independent grocery comparison project.</p></div><p>Source data: KPDN / DOSM, <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0<span class="sr-only"> (opens in a new tab)</span></a>.<br />Independent transformations.</p></footer>
