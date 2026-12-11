<script lang="ts">
  import { navigating, page } from '$app/state';
  import { goto } from '$app/navigation';
  import { onDestroy, onMount, tick } from 'svelte';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import BasketBreakdown from '#lib/components/BasketBreakdown.svelte';
  import BasketPhotoStrip from '#lib/components/BasketPhotoStrip.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import StoreLogo from '#lib/components/StoreLogo.svelte';
  import StoreLogoCredits from '#lib/components/StoreLogoCredits.svelte';
  import NearbyStores from '#lib/components/NearbyStores.svelte';
  import StoreDirections from '#lib/components/StoreDirections.svelte';
  import DistrictSelect from '#lib/components/DistrictSelect.svelte';
  import Icon from '#lib/components/Icon.svelte';
  import { getBasketContext } from '#lib/basket-context.svelte.ts';
  import { basketComparisonSchema, basketItemsSchema, comparisonAreas, isoDate, type BasketComparison, type CatalogueScreenData, type Item, type NearbyRequest } from '#lib/contracts.ts';
  import { contextNavigationUrl, formatMoney } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date, message } = useLanguage();

  let { data }: { data: CatalogueScreenData } = $props();
  const basket = getBasketContext();
  let enhanced = $state(false);
  let lookup = $state<{query: string; attempt: number; items: Item[] | null} | null>(null);
  let lookupAttempt = $state(0);
  let drafts = $state<Record<number, string>>({});
  let draftErrors = $state<Record<number, string>>({});
  let draftRevision = $state(0);
  let filterDraft = $state<[string, string] | null>(null);
  let settingsOpen = $state<boolean>();
  let nearbyState = $state<{ context: string; enabled: boolean; origin: NearbyRequest | null; pending: boolean } | null>(null);
  let nearbyRevision = $state(0);
  let responseState = $state<{ key: string; value: BasketComparison } | null>(null);
  let failureState = $state<{ key: string; message: string } | null>(null);
  let activeRequest = $state<{ key: string; pointer: boolean } | null>(null);
  let generation = 0;
  let settingsGeneration = 0;
  let disposed = false;
  let resultsHeading = $state<HTMLHeadingElement>();
  let controller: AbortController | null = null;
  const districts = $derived(comparisonAreas(data.locations ?? data.status));
  const releaseId = $derived(data.status?.release_id ?? null);
  const browseUrl = $derived(contextNavigationUrl('/', page.url.searchParams));
  const lookupQuery = $derived.by(() => {
    if (!releaseId || data.invalidQuery || data.problem || basket.lines.length === 0) return '';
    const params = new URLSearchParams({release_id: releaseId});
    for (const line of basket.lines) params.append('item_code', String(line.item_code));
    return params.toString();
  });
  const checkedItems = $derived(lookup?.query === lookupQuery && lookup.attempt === lookupAttempt ? lookup.items : undefined);
  const checkedByCode = $derived(new Map(checkedItems?.map(item => [item.item_code, item])));
  const checkingItems = $derived(Boolean(lookupQuery) && checkedItems === undefined);
  const identities = $derived(basket.lines.map((line) => {
    const item = checkedByCode.get(line.item_code);
    const changed = Boolean(checkedItems) && (!item || item.item !== line.item || item.unit !== line.unit);
    return { line, item, changed };
  }));
  const identityProblem = $derived(identities.some((entry) => entry.changed));
  const hasDraftError = $derived(basket.lines.some((line) => Boolean(draftErrors[line.item_code])));
  const comparisonContext = $derived(JSON.stringify([data.districtId, data.asOf, releaseId, filterDraft]));
  const nearby = $derived(nearbyState?.context === comparisonContext ? nearbyState : null);
  const contextKey = $derived(JSON.stringify([data.districtId, data.asOf, releaseId, basket.revision, draftRevision, nearbyRevision]));
  const result = $derived(responseState?.key === contextKey ? responseState.value : null);
  const comparedItems = $derived(new Map(result?.items.map((entry) => [entry.item.item_code, entry])));
  const photoCredits = $derived([
    ...identities.flatMap((entry) => !entry.changed && entry.item?.image ? [entry.item.image] : []),
    ...(result?.items ?? []).flatMap((entry) => entry.item.image ? [entry.item.image] : []),
  ].filter((asset, index, assets) => assets.findIndex((candidate) => candidate.asset_id === asset.asset_id) === index));
  const problem = $derived(failureState?.key === contextKey ? failureState.message : null);
  const pending = $derived(activeRequest?.key === contextKey);
  const filtersUnapplied = $derived(filterDraft !== null && (filterDraft[0] !== data.districtId || filterDraft[1] !== data.asOf));
  const displayedSettings = $derived(filterDraft ?? [data.districtId, data.asOf]);
  const comparisonDateLabel = $derived(isoDate.safeParse(data.asOf).success ? date(data.asOf, true) : t('Choose a valid date', 'Pilih tarikh yang sah'));
  const canCompare = $derived(basket.ready && basket.lines.length > 0 && Boolean(checkedItems) && !identityProblem && !hasDraftError && !filtersUnapplied &&
    !data.problem && !data.invalidQuery && releaseId !== null && navigating.to === null &&
    (!nearby?.enabled || Boolean(nearby.origin) && !nearby.pending));
  const retryUrl = $derived('/basket?' + new URLSearchParams({ district: data.districtId,
    ...(data.status || page.url.searchParams.has('as_of') ? { as_of: page.url.searchParams.get('as_of') ?? data.asOf } : {}) }));

  function invalidate(clearResult = true): void {
    ++generation;
    controller?.abort();
    controller = null;
    if (clearResult) responseState = null;
    failureState = null;
    activeRequest = null;
  }

  $effect(() => { contextKey; ++generation; controller?.abort(); controller = null; });
  $effect(() => {
    const query = lookupQuery;
    if (!query) return;
    const request = new AbortController();
    void checkSavedItems(query, lookupAttempt, request.signal);
    return () => request.abort();
  });
  onMount(() => { enhanced = true; });
  onDestroy(() => { disposed = true; ++generation; ++settingsGeneration; controller?.abort(); });

  async function checkSavedItems(query: string, attempt: number, signal: AbortSignal): Promise<void> {
    try {
      const response = await fetch(`/basket/items?${query}`, { signal });
      if (!response.ok) throw new Error('Saved item lookup failed');
      const { items } = basketItemsSchema.parse(await response.json());
      if (!signal.aborted) lookup = { query, attempt, items };
    } catch {
      if (!signal.aborted) lookup = { query, attempt, items: null };
    }
  }

  async function applySettings(event: Event): Promise<void> {
    if (event.type === 'submit') event.preventDefault();
    if (!(event.currentTarget instanceof HTMLFormElement)) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    const district = String(fields.get('district') ?? '');
    const asOf = String(fields.get('as_of') ?? '');
    filterDraft = [district, asOf];
    const intent = ++settingsGeneration;
    invalidate();
    if (!district || !form.checkValidity()) return;
    const query = new URLSearchParams({district, as_of: asOf});
    if (releaseId) query.set('release_id', releaseId);
    const destination = `/basket?${query}`;
    try {
      await goto(destination, {reset: false});
      if (!disposed && intent === settingsGeneration) filterDraft = null;
    } catch {
      if (!disposed && intent === settingsGeneration) window.location.assign(destination);
    }
  }

  function nearbyChanged(state: { enabled: boolean; origin: NearbyRequest | null; pending: boolean }): void {
    invalidate(); nearbyRevision++;
    nearbyState = {context: comparisonContext, ...state};
  }

  function recordedDates(lines: BasketComparison['complete_stores'][number]['lines']): string {
    const dates = lines.flatMap((line) => line.observed_on ? [line.observed_on] : []).sort();
    if (!dates.length) return t('No eligible observations', 'Tiada rekod harga yang layak');
    const label = t('Recorded', 'Direkod pada');
    return dates[0] === dates[dates.length - 1] ? `${label} ${date(dates[0], true)}` :
      `${label} ${date(dates[0])}–${date(dates[dates.length - 1], true)}`;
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
      draftErrors[code] = t(`Use ${rule.min} to ${rule.max}, in steps of ${rule.step} quoted units.`, `Masukkan ${rule.min} hingga ${rule.max}, dalam gandaan ${rule.step} unit.`);
      return;
    }
    draftErrors[code] = basket.update(code, quantity) ? '' : message(basket.notice) ?? t('Check this quantity.', 'Semak kuantiti ini.');
  }

  function remove(code: number): void {
    invalidate();
    delete drafts[code];
    delete draftErrors[code];
    basket.remove(code);
  }

  async function compare(limit = 25, pointer = false): Promise<void> {
    if (!canCompare || pending) return;
    const focusedControl = document.activeElement;
    invalidate(limit === 25);
    const requestGeneration = generation;
    const requestKey = contextKey;
    const requestController = new AbortController();
    controller = requestController;
    activeRequest = { key: requestKey, pointer };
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
      if (requestGeneration === generation && requestKey === contextKey) {
        responseState = { key: requestKey, value: parsed.data };
        if (limit === 25) {
          await tick();
          if (requestGeneration === generation && requestKey === contextKey &&
            (document.activeElement === focusedControl || document.activeElement === document.body)) {
            resultsHeading?.focus({preventScroll: true});
            resultsHeading?.scrollIntoView({block: 'nearest', behavior: 'instant'});
          }
        }
      }
    } catch (error) {
      if (requestGeneration === generation && requestKey === contextKey && !requestController.signal.aborted)
        failureState = { key: requestKey, message: error instanceof Error ? error.message : 'The comparison could not be loaded. Please try again.' };
    } finally {
      if (requestGeneration === generation) { activeRequest = null; controller = null; }
    }
  }
</script>

{#snippet comparisonSettings()}
  <details class="shop-settings basket-settings" open={settingsOpen ?? Boolean(data.invalidQuery)}
    ontoggle={(event) => settingsOpen = event.currentTarget.open}>
    <summary class="basket-settings-summary">{t('Comparison settings', 'Tetapan perbandingan')} <span>{districts.find(place => place.district_id === data.districtId)?.district ?? t('Choose an area', 'Pilih kawasan')} · {comparisonDateLabel}</span></summary>
    <form method="GET" action="/basket" class="comparison-controls basket-context-controls" data-enhanced={enhanced} oninput={applySettings} onsubmit={applySettings}>
      <div><label for="basket-district">{t("Compare in", "Kawasan perbandingan")}</label>
        <DistrictSelect id="basket-district" {districts} value={displayedSettings[0]} />
      </div>
      <div><label for="basket-date">{t("Comparison date", "Tarikh perbandingan")}</label><input id="basket-date" name="as_of" type="date" value={displayedSettings[1]} max={data.today} required /></div>
      {#if releaseId}<input type="hidden" name="release_id" value={releaseId} />{/if}
      {#if !enhanced}<button class="button secondary" type="submit">{t("Apply settings", "Gunakan tetapan")}</button>{/if}
    </form>
    {#if filtersUnapplied && navigating.to === null}<p class="basket-validation" role="status">{t("Choose a valid area and date.", "Pilih kawasan dan tarikh yang sah.")}</p>{/if}
  </details>
{/snippet}

<svelte:head><title>{t('My basket', 'Bakul saya')} | Bakul Bijak</title><meta name="description" content={t('Save items and quantities, then compare recorded store estimates.', 'Simpan barang dan kuantiti, kemudian bandingkan anggaran berdasarkan rekod harga kedai.')} /></svelte:head>
<a href="#basket-content" class="skip-link">{t("Skip to basket", "Langkau ke bakul")}</a>
<AppHeader />

<main id="basket-content" class="page-shell basket-shell">
  <div class="basket-heading"><h1>{t("My basket", "Bakul saya")}</h1></div>
  {#if basket.notice}<p class="basket-storage-notice" role="status">{message(basket.notice)}</p>{/if}
  <noscript><div class="notice"><p>{t("Enable JavaScript to save and compare a basket in this browser. You can still browse recorded item prices.", "Dayakan JavaScript untuk menyimpan dan membandingkan bakul dalam pelayar ini. Anda masih boleh melihat rekod harga barang.")}</p><a href={browseUrl} class="text-link">{t("Browse items", "Cari barang")}</a></div></noscript>

  <div class="basket-workspace">
    <div class="basket-entry">
      {#if !basket.ready}
        <p class="basket-loading" role="status">{t("Loading your saved basket…", "Memuatkan bakul yang disimpan…")}</p>
      {:else if basket.lines.length === 0}
        <section class="basket-empty content-section"><h2>{t("Your basket is empty", "Bakul anda kosong")}</h2><p>{t("Add items to compare the cost of your list.", "Tambah barang untuk membandingkan jumlah harga.")}</p><a class="button primary" href={browseUrl}>{t("Browse items", "Cari barang")}</a></section>
      {:else}
        <section class="basket-editor" aria-labelledby="basket-items-heading">
          <div class="basket-section-heading">
            <div>
              <h2 id="basket-items-heading">{t('Shopping list', 'Senarai belian')}</h2>
              <p>{basket.lines.length} {t(basket.lines.length === 1 ? 'exact item' : 'exact items', 'barang')}</p>
            </div>
            <a href={browseUrl} class="text-link">{t('Add more items', 'Tambah barang lain')}</a>
          </div>
          <ul class="basket-lines">
            {#each identities as entry (entry.line.item_code)}
              {@const label = name(entry.line)}
              <li>
                <div class="basket-editor-photo" data-testid="basket-editor-photo"><ItemPhoto media={!entry.changed ? entry.item?.image : null} itemName={label} size="compact" /></div>
                <div class="basket-line-body">
                  <div class="basket-saved-copy">
                    <h3>{label}</h3>
                    {#if entry.changed}<p class="basket-validation">{t("This saved identity is missing or changed in this release. Remove it and add the current exact item from Browse.", "Maklumat barang yang disimpan tiada atau telah berubah. Keluarkannya dan tambah semula barang yang sepadan.")}</p>{/if}
                  </div>
                  <div class="basket-quantity">
                    <label for={`quantity-${entry.line.item_code}`}>{t('Quantity of', 'Kuantiti bagi')} {entry.line.unit}</label>
                    <input id={`quantity-${entry.line.item_code}`} type="text" inputmode={entry.item?.quantity_rule?.step === '1' ? 'numeric' : 'decimal'} enterkeyhint="done" value={drafts[entry.line.item_code] ?? entry.line.quantity} oninput={(event) => quantityChanged(entry.line.item_code, entry.item, event)} disabled={!entry.item || entry.changed} aria-invalid={Boolean(draftErrors[entry.line.item_code])} aria-describedby={draftErrors[entry.line.item_code] ? `quantity-note-${entry.line.item_code}` : undefined} />
                    <button type="button" class="button secondary basket-remove" onclick={() => remove(entry.line.item_code)} aria-label={`${t('Remove', 'Keluarkan')} ${label}`}>
                      <Icon name="remove" />
                      {t('Remove', 'Keluarkan')}
                    </button>
                    {#if draftErrors[entry.line.item_code]}<p id={`quantity-note-${entry.line.item_code}`} class="basket-validation" role="alert">{draftErrors[entry.line.item_code]}</p>{/if}
                  </div>
                </div>
              </li>
            {/each}
          </ul>
        </section>
      {/if}
    </div>

    <div class="basket-comparison">
      <section aria-labelledby="basket-compare-heading">
        <h2 id="basket-compare-heading">{t('Compare stores', 'Bandingkan kedai')}</h2>
        {#if data.invalidQuery}<div class="notice error-notice" role="alert"><h3>{t('Check the comparison filters', 'Semak penapis perbandingan')}</h3><p>{message(data.invalidQuery)}</p><a class="button secondary" href="/basket">{t('Reset filters', 'Tetapkan semula penapis')}</a></div>
        {:else if data.problem}<div class="notice error-notice" role="alert"><h3>{t('Item data is temporarily unavailable', 'Maklumat barang tidak tersedia buat sementara')}</h3><p>{message(data.problem)}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a></div>{/if}
        {#if data.status?.status === 'stale'}<div class="notice freshness-notice" role="status"><strong>{t('Source observations are older than seven days.', 'Rekod sumber melebihi tujuh hari.')}</strong><p>{t('Latest recorded date', 'Tarikh rekod terkini')}: {date(data.status.max_observed_on, true)}. {t('Nearby locations do not make stale prices eligible; missing basket prices remain unknown.', 'Harga lama tidak layak walaupun kedainya berdekatan. Harga barang tanpa rekod tidak diketahui.')}</p></div>{/if}
        <div class="basket-compare-panel">
          {@render comparisonSettings()}
          {#if basket.ready && basket.lines.length > 0}
            {#key comparisonContext}<NearbyStores district={data.districtId} {releaseId} onchange={nearbyChanged} />{/key}
            <div class="basket-compare-action">
              <button class="button primary" type="button" disabled={!canCompare} aria-busy={pending || checkingItems}
                onclick={(event) => compare(25, event.detail > 0)}>{t("Compare recorded prices", "Bandingkan rekod harga")}</button>
              {#if pending || filtersUnapplied && navigating.to !== null}
                <p class="basket-comparison-feedback" role="status" data-pointer-feedback={pending && activeRequest?.pointer === true}>
                  {pending ? t('Checking complete and partial store coverage…', 'Menyemak liputan harga di kedai…') : t('Applying comparison settings…', 'Menggunakan tetapan perbandingan…')}
                </p>
              {:else if checkingItems}<p class="basket-comparison-feedback" role="status">{t('Checking saved items…', 'Menyemak barang yang disimpan…')}</p>{/if}
              <p>{t("Uses observations up to seven calendar days old.", "Menggunakan rekod dalam tempoh tujuh hari kalendar.")}</p>
            </div>
            {#if checkedItems === null}
              <div class="notice error-notice" role="alert"><p>{t('Saved items could not be checked.', 'Barang yang disimpan tidak dapat disemak.')}</p><button class="button secondary" type="button" onclick={() => lookupAttempt++}>{t('Try item check again', 'Cuba semak barang semula')}</button></div>
            {:else if identityProblem}<p class="basket-validation" role="alert">{t("Resolve the saved item identities before comparing.", "Semak padanan barang yang disimpan sebelum membandingkan.")}</p>{/if}
          {/if}
        </div>
        {#if problem}<div class="notice error-notice" role="alert"><h3>{t('Comparison could not be completed', 'Perbandingan tidak dapat diselesaikan')}</h3><p>{message(problem)}</p><button type="button" class="button secondary" onclick={(event) => compare(25, event.detail > 0)} disabled={!canCompare}>{t('Try comparison again', 'Cuba bandingkan semula')}</button></div>{/if}
      </section>

      {#snippet storeCard(store: BasketComparison['complete_stores'][number], itemCount: number)}
        {@const missing = store.missing_item_codes}
        {@const amount = missing.length ? store.subtotal : store.total}
        {@const pricedLines = store.lines.filter((line) => line.unit_price !== null)}
        {@const pricedItems = pricedLines.flatMap((line) => comparedItems.get(line.item_code) ?? [])}
        <details class={['basket-store', missing.length > 0 && 'basket-partial']}>
          <summary class="basket-branded-summary">
            <span class="basket-store-heading">{store.premise}</span>
            <span class={['basket-store-total', { 'basket-estimate-known': !missing.length && amount !== null }]}>
              <small>{missing.length ? t('Subtotal', 'Subjumlah') : t('Complete total', 'Jumlah lengkap')}</small>
              <strong class="basket-store-amount">{amount !== null ? formatMoney(amount) : t('Unknown', 'Tidak diketahui')}</strong>
            </span>
            <span class="basket-store-brand"><StoreLogo chain={store.chain} /></span>
            <span class="basket-store-meta">
              {#if missing.length}<strong class="basket-missing-badge">{t(`Missing ${missing.length}`, `${missing.length} tanpa harga`)}</strong>{/if}
              <span>{t(`${store.covered_count} of ${itemCount} items covered`, `${store.covered_count} daripada ${itemCount} barang mempunyai harga`)}</span>
              <span>{recordedDates(pricedLines)}</span>
              {#if store.distance_km !== null}<span class="basket-store-distance">{store.estimated_location ? `≈ ${store.distance_km.toFixed(1)} ${t('km · estimated location', 'km · lokasi anggaran')}` : `${store.distance_km.toFixed(2)} ${t('km away · straight line', 'km · garis lurus')}`}</span>{/if}
            </span>
            <BasketPhotoStrip items={pricedItems} />
            <span class="basket-store-disclosure">
              <span class="sr-only">{t("View breakdown", "Lihat perincian")}</span>
              <Icon name="plus" size={20} class="disclosure-plus" />
              <Icon name="minus" size={20} class="disclosure-minus" />
            </span>
          </summary>
          <div class="basket-store-details">
            {#if missing.length}
              <div class="basket-missing">
                <strong>{t("Missing items", "Barang tanpa harga")}</strong>
                <ul>
                  {#each missing as code (code)}
                    {@const matched = comparedItems.get(code)}
                    <li>{matched ? name(matched.item) : `${t('Item', 'Barang')} ${code}`}</li>
                  {/each}
                </ul>
              </div>
            {/if}
            <BasketBreakdown lines={pricedLines} items={pricedItems} />
            <p class="basket-store-address">{store.address ?? t('Address not supplied', 'Alamat tidak tersedia')}{!missing.length && store.premise_type ? ` · ${store.premise_type}` : ''}</p>
            <StoreDirections directions={store.directions} />
          </div>
        </details>
      {/snippet}

      {#if result}
        <section class="basket-results" aria-labelledby="basket-results-heading" aria-live="polite"><h2 id="basket-results-heading" class="basket-results-heading" tabindex="-1" bind:this={resultsHeading}>{t('Recorded basket estimates', 'Anggaran kos bakul')}</h2><p class="basket-results-context">{result.district.district} · {date(result.as_of, true)} · {t(`observations up to ${result.max_age_days} days old.`, `rekod dalam tempoh ${result.max_age_days} hari.`)}</p>
          {#if result.nearby}<div class="nearby-result-coverage">
            <p><strong>{t(`${result.nearby.within_radius_count} ${result.nearby.within_radius_count === 1 ? 'store' : 'stores'} within ${result.nearby.radius_km} km`, `${result.nearby.within_radius_count} kedai dalam radius ${result.nearby.radius_km} km`)}</strong> {t('in', 'di')} {result.district.district}.
              {#if result.nearby.estimated_within_radius_count}
                {t(result.nearby.estimated_within_radius_count === 1 ? 'One store has an estimated location.' : `${result.nearby.estimated_within_radius_count} stores have estimated locations.`, `${result.nearby.estimated_within_radius_count} kedai mempunyai lokasi anggaran.`)}
              {/if}
              {#if result.nearby.excluded_location_count}
                {t(`${result.nearby.excluded_location_count} ${result.nearby.excluded_location_count === 1 ? 'store lacks' : 'stores lack'} a usable location in this area.`, `${result.nearby.excluded_location_count} kedai di kawasan ini tiada lokasi yang layak.`)}
              {/if}
            </p>
            {#if result.nearby.within_radius_count === 0}<p>{t("No stores are inside this radius. Choose a larger radius, another starting point, or turn Nearby stores off.", "Tiada kedai dalam radius ini. Pilih radius lebih besar, lokasi lain, atau matikan Kedai berdekatan.")}</p>{/if}
            {#if !result.nearby.navigation_available}<p>{t("Directions are available only for today's comparison against the active data release.", "Panduan arah tersedia untuk perbandingan hari ini bagi keluaran data aktif sahaja.")}</p>{/if}
            <p>{t("Distances are straight-line estimates, not driving distance or time.", "Jarak dianggarkan dalam garis lurus. Jarak dan masa pemanduan boleh berbeza.")}</p></div>{/if}
          <section class="basket-result-section basket-results-complete" aria-labelledby="complete-heading"><h3 id="complete-heading">{t('Complete store estimates', 'Anggaran kedai lengkap')} <span>({result.complete_count})</span></h3><p>{t('Every requested item has an eligible recorded price. Ranked by full basket total.', 'Semua barang mempunyai rekod harga yang layak. Susunan mengikut jumlah penuh bakul.')}</p>
            {#if result.complete_stores.length === 0}<div class="basket-no-coverage">{t("No store has a fresh observation for every item. Partial coverage is listed separately below.", "Tiada kedai mempunyai rekod terkini bagi semua barang. Kedai dengan liputan separa disenaraikan di bawah.")}</div>{/if}
            {#each result.complete_stores as store (store.premise_code)}
              {@render storeCard(store, result.items.length)}
            {/each}
          </section>
          <section class="basket-result-section" aria-labelledby="partial-heading"><h3 id="partial-heading">{t('Stores with missing items', 'Kedai tanpa harga bagi sesetengah barang')} <span>({result.partial_count})</span></h3><p>{t('Listed by coverage. These subtotals cannot be compared with a complete basket total.', 'Disusun mengikut liputan. Subjumlah ini hanya meliputi sebahagian daripada bakul.')}</p>
            {#if result.partial_stores.length === 0}<p class="basket-no-coverage">{t("No partially covered stores.", "Tiada kedai dengan liputan separa.")}</p>{/if}
            {#each result.partial_stores as store (store.premise_code)}
              {@render storeCard(store, result.items.length)}
            {/each}
          </section>
          {#if result.has_more_complete || result.has_more_partial}<div class="basket-more"><p>{t(`Showing up to ${result.limit} stores per group.`, `Memaparkan sehingga ${result.limit} kedai bagi setiap kumpulan.`)}</p><button type="button" class="button secondary" onclick={() => compare(result!.limit < 50 ? 50 : 100)} disabled={result.limit >= 100} aria-busy={pending}>{t('Show more stores', 'Tunjukkan lebih banyak kedai')}</button></div>{/if}
          <p class="basket-results-context">{result.unavailable_count} {t(`${result.unavailable_count === 1 ? 'store has' : 'stores have'} no eligible observations for this basket.`, 'kedai tiada rekod harga yang layak bagi bakul ini.')}</p>
          <section class="basket-theory" aria-labelledby="theory-heading"><h3 id="theory-heading">{t("Item-by-item minimum", "Harga minimum setiap barang")}</h3><p>{t("A theoretical estimate using each item's cheapest eligible observation across stores. It excludes stock availability, travel, delivery fees and unrecorded promotions.", "Anggaran teori menggunakan harga terendah yang layak bagi setiap barang. Stok, perjalanan, kos penghantaran dan promosi tanpa rekod tidak diambil kira.")}</p>
            {#if result.multi_store.status === 'complete'}<p class="basket-theory-amount"><strong>{formatMoney(result.multi_store.total!)}</strong><span>{t(`across ${result.multi_store.store_count} ${result.multi_store.store_count === 1 ? 'store' : 'stores'}`, `daripada ${result.multi_store.store_count} kedai`)}</span></p>
            {:else if result.multi_store.status === 'partial'}<p class="basket-theory-amount"><strong>{result.multi_store.subtotal !== null ? formatMoney(result.multi_store.subtotal) : t('Unknown', 'Tidak diketahui')}</strong><span>{t(`Subtotal only · ${result.multi_store.covered_count} of ${result.items.length} items covered`, `Subjumlah sahaja · ${result.multi_store.covered_count} daripada ${result.items.length} barang`)}</span></p><p>{t('Missing observations prevent a complete theoretical total.', 'Jumlah penuh tidak tersedia kerana sebahagian harga tiada dalam rekod.')}</p>
            {:else}<p class="basket-no-coverage">{t("No eligible observations are available for this basket. The total is unknown.", "Tiada rekod harga yang layak bagi bakul ini. Jumlahnya tidak diketahui.")}</p>{/if}
            <details class="basket-theory-details"><summary>{t("Selected stores, item prices and dates", "Kedai terpilih, harga dan tarikh rekod")}</summary><BasketBreakdown lines={result.multi_store.lines} items={result.items} /></details>
          </section>
          <StoreLogoCredits id="basket-store-logo-credits" chains={[
            ...result.complete_stores.map((store) => store.chain),
            ...result.partial_stores.map((store) => store.chain),
            ...result.multi_store.lines.map((line) => line.chain),
          ]} />
        </section>
      {/if}
    </div>
  </div>
  {#if basket.ready && basket.lines.length > 0}
    <div class="basket-photo-note">
      {#if photoCredits.length > 0}<details id="basket-photo-credits" class="image-credits basket-photo-credits"><summary>{t('Photo credits', 'Kredit foto')} <span>{photoCredits.length} {t(photoCredits.length === 1 ? 'image' : 'images', 'foto')}</span></summary><p>{t('Illustrative photos help you recognise items. Check the name and unit for the exact match.', 'Foto ilustrasi membantu anda mengenali barang. Semak nama dan unit untuk padanan tepat.')}</p><ul>
        {#each photoCredits as media (media.asset_id)}<li><strong>{media.title}</strong><span>{t('By', 'Oleh')} {media.author}.</span><a href={media.source_url} target="_blank" rel="noreferrer">{t('Photo source', 'Sumber foto')}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a><a href={media.license_url} target="_blank" rel="noreferrer">{media.license_name}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a><span>{media.changes}</span></li>{/each}
      </ul></details>{/if}
    </div>
  {/if}
  <details class="shop-settings price-methodology">
    <summary>{t("About these estimates", "Tentang anggaran ini")}</summary>
    <p>{t("Estimates use recorded prices. Shelf prices and stock may differ. Each line is rounded to sen before it is added to the total. Bakul Bijak saves your items and quantities and fetches prices each time you compare.", "Anggaran menggunakan rekod harga. Harga di rak dan stok mungkin berbeza. Kos setiap barang dibundarkan kepada sen sebelum dijumlahkan. Bakul Bijak menyimpan barang dan kuantiti anda dan mendapatkan harga setiap kali anda membuat perbandingan.")}</p>
  </details>
</main>
<ShopFooter />

<style>
  .basket-shell {
    max-width: 1184px;
    container: basket / inline-size;
  }
  .basket-heading { margin: 0 0 var(--space-4); }
  .basket-heading h1 {
    font-size: var(--text-3xl);
    font-weight: var(--weight-strong);
    letter-spacing: -.025em;
  }
  .basket-workspace { display: grid; gap: var(--space-6); align-items: start; }
  .basket-entry {
    min-width: 0;
    container: basket-entry / inline-size;
  }
  .basket-comparison { min-width: 0; container: basket-comparison / inline-size; }
  .basket-editor { margin: 0; }
  .basket-section-heading h2, #basket-compare-heading {
    color: var(--brand-green);
    font-size: var(--text-xl);
    font-weight: var(--weight-strong);
    line-height: 1.35;
  }
  .basket-section-heading p { color: var(--muted); font-size: var(--text-sm); }
  .basket-section-heading > a { font-size: var(--text-sm); }
  .basket-lines { margin-top: var(--space-2); }
  .basket-lines > li {
    grid-template-columns: 4rem minmax(0, 1fr);
    align-items: start;
    gap: var(--space-3);
    padding-block: var(--space-3);
  }
  .basket-line-body {
    display: grid;
    min-width: 0;
    gap: var(--space-1);
  }
  .basket-saved-copy h3 { font-size: var(--text-base); font-weight: var(--weight-strong); line-height: 1.35; overflow-wrap: anywhere; }
  .basket-editor-photo :global(.item-photo-frame) { border-radius: 0; }
  .basket-quantity {
    grid-template-columns: minmax(var(--tap-target), 4.5rem) minmax(var(--tap-target), max-content);
    align-items: center;
  }
  .basket-quantity > label { line-height: 1.35; overflow-wrap: anywhere; }
  .basket-quantity input {
    min-width: 0;
    padding: var(--space-2);
    border-radius: var(--radius-xs);
    font-variant-numeric: tabular-nums;
  }
  .basket-remove { min-width: var(--tap-target); border-radius: var(--radius-xs); }
  .basket-compare-panel {
    padding-inline: var(--space-3);
    margin-top: var(--space-2);
    border-block: 1px solid var(--line);
    background: var(--paper);
  }
  .basket-compare-panel .basket-settings { margin: 0; border-top: 0; }
  .basket-compare-panel .basket-settings:last-child { border-bottom: 0; }
  .basket-settings-summary > span {
    display: block;
    margin: var(--space-05) 0 0;
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }
  .basket-context-controls { grid-template-columns: minmax(0, 1fr); gap: var(--space-2); }
  .basket-compare-panel :global(.nearby-panel) { margin: 0; padding-block: var(--space-1); }
  .basket-compare-panel :global(.nearby-panel:has(.nearby-options)) { padding-bottom: var(--space-3); }
  .basket-compare-action { margin: 0; padding-block: var(--space-3); }
  .basket-compare-action > .button { width: 100%; min-width: 0; border-radius: var(--radius-xs); }
  .basket-compare-action > p { margin-top: var(--space-2); }
  .basket-compare-panel > .notice, .basket-compare-panel > .basket-validation { margin: 0 0 var(--space-3); }

  .basket-results {
    min-width: 0;
    margin-top: var(--space-6);
    padding-top: var(--space-4);
  }
  .basket-results-context { font-size: var(--text-sm); }
  .basket-results > h2 { scroll-margin-block-end: min(15rem, 35vh); }
  .basket-result-section { margin-top: var(--space-5); }
  .basket-result-section > h3 { font-size: var(--text-xl); }
  .basket-results-complete > h3 {
    padding-bottom: var(--space-1);
    border-bottom: 2px solid var(--brand-yellow);
  }
  .basket-result-section > p { font-size: var(--text-sm); line-height: 1.55; }
  .basket-result-section > .basket-no-coverage { padding: var(--space-3) 0 0; }
  .basket-store {
    margin: 0;
    border: 0;
    border-bottom: 1px solid var(--line);
    border-radius: 0;
  }
  .basket-store:first-of-type { margin-top: var(--space-2); border-top: 1px solid var(--line); }
  #basket-content .basket-branded-summary {
    grid-template-columns: minmax(0, 1fr) max-content var(--tap-target);
    grid-template-areas: 'name name brand' 'total total disclosure' 'meta photos photos';
    align-items: center;
    gap: var(--space-1) var(--space-2);
    padding: var(--space-3);
  }
  .basket-branded-summary::-webkit-details-marker { display: none; }
  .basket-branded-summary > .basket-store-heading { align-self: start; }
  #basket-content .basket-store-total {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: var(--space-05) var(--space-2);
    min-width: 0;
    width: fit-content;
    max-width: 100%;
    padding: var(--space-2);
    background: var(--canvas);
    font-size: var(--text-xl);
    text-align: start;
  }
  #basket-content .basket-estimate-known {
    color: var(--brand-green);
    background: var(--brand-yellow);
    font-size: var(--text-2xl);
  }
  .basket-store-total > small { color: inherit; margin: 0; }
  .basket-store-amount { min-width: 0; overflow-wrap: anywhere; }
  .basket-branded-summary > :global(.basket-photo-strip) { justify-self: end; }
  @container basket-comparison (width < 31rem) {
    .basket-branded-summary :global(.basket-photo-strip-item) { width: var(--space-8); height: var(--space-8); }
    .basket-branded-summary :global(.basket-photo-strip-item .item-photo-compact) { width: var(--space-8); flex-basis: var(--space-8); }
  }
  .basket-store[open] .basket-store-details {
    border-top: 1px solid var(--line);
    padding-top: var(--space-3);
  }
  .basket-theory-amount > strong { font-size: var(--text-2xl); }

  @container basket-entry (min-width: 32rem) {
    .basket-lines > li { align-items: center; }
    .basket-line-body { grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-4); align-items: center; }
  }
  @container basket-comparison (min-width: 31rem) {
    .basket-context-controls { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
    .basket-context-controls > .button { grid-column: 1 / -1; width: fit-content; }
    .basket-compare-action > .button { width: auto; }
    #basket-content .basket-branded-summary {
      grid-template-columns: minmax(0, 1fr) minmax(6rem, 28%) var(--tap-target);
      grid-template-areas: 'name total brand' 'meta total disclosure' 'photos total disclosure';
    }
    #basket-content .basket-store-total {
      width: 100%;
      flex-direction: column;
      justify-content: center;
      align-items: flex-start;
    }
    .basket-branded-summary > :global(.basket-photo-strip) { justify-self: start; }
  }
  @container basket (min-width: 56rem) {
    .basket-heading h1 { font-size: var(--text-5xl); }
    .basket-workspace {
      grid-template-columns: minmax(0, 5fr) minmax(0, 6fr);
      gap: var(--space-8);
    }
  }
  .basket-store-disclosure :global(.disclosure-minus),
  .basket-store[open] .basket-store-disclosure :global(.disclosure-plus) { display: none; }
  .basket-store[open] .basket-store-disclosure :global(.disclosure-minus) { display: block; }
</style>
