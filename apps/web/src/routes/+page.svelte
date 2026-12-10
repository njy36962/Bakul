<script lang="ts">
  import { beforeNavigate, goto } from '$app/navigation';
  import { navigating, page } from '$app/state';
  import { onDestroy, onMount } from 'svelte';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import AboutPrices from '#lib/components/AboutPrices.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import AddToBasket from '#lib/components/AddToBasket.svelte';
  import CategorySelect from '#lib/components/CategorySelect.svelte';
  import DistrictSelect from '#lib/components/DistrictSelect.svelte';
  import Icon from '#lib/components/Icon.svelte';
  import { comparisonAreas, type CatalogueItem, type CatalogueScreenData } from '#lib/contracts.ts';
  import { catalogueUrl, formatMoney, itemUrl } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date, category: categoryName, message } = useLanguage();

  let { data }: { data: CatalogueScreenData } = $props();
  type FilterDraft = { q: string; category: string; district: string; as_of: string };
  let searchTimer: ReturnType<typeof setTimeout> | undefined;
  let draftFilters = $state<FilterDraft | null>(null);
  let searchPending = $state(false);
  let enhanced = $state(false);
  let intentGeneration = 0;
  let disposed = false;
  const displayedFilters = $derived(draftFilters ?? {
    q: data.q, category: data.category, district: data.districtId, as_of: data.asOf,
  });
  const loading = $derived(navigating.to !== null || searchPending);
  const districts = $derived(comparisonAreas(data.locations ?? data.status));
  const district = $derived(districts.find((place) => place.district_id === data.districtId));
  const categories = $derived(data.catalogue?.categories ?? []);
  const itemGroups = $derived.by(() => {
    const groups: { category: string; firstCode: number; items: CatalogueItem[] }[] = [];
    for (const item of data.catalogue?.items ?? []) {
      const previous = groups.at(-1);
      if (previous?.category === item.item_category) {
        previous.items.push(item);
      } else {
        groups.push({ category: item.item_category, firstCode: item.item_code, items: [item] });
      }
    }
    return groups;
  });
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

  function watchTitle(heading: HTMLHeadingElement) {
    const title = heading.parentElement;
    if (!title) return;
    title.removeAttribute('data-dismissed');
    const measure = () => title.toggleAttribute('data-truncated', heading.scrollHeight > heading.clientHeight + 1);
    const observer = new ResizeObserver(measure);
    observer.observe(heading);
    document.fonts.addEventListener('loadingdone', measure);
    return () => {
      observer.disconnect();
      document.fonts.removeEventListener('loadingdone', measure);
    };
  }

  function restoreTitleTooltip(event: PointerEvent): void {
    if (!(event.target instanceof Element)) return;
    const title = event.target.closest('.catalogue-title[data-dismissed]');
    if (title && !(event.relatedTarget instanceof Node && title.contains(event.relatedTarget))) {
      title.removeAttribute('data-dismissed');
    }
  }

  function dismissTitleTooltip(event: KeyboardEvent): void {
    if (event.key !== 'Escape') return;
    for (const title of document.querySelectorAll('.catalogue-title[data-truncated]:hover, .catalogue-item:focus-visible .catalogue-title[data-truncated]')) {
      title.setAttribute('data-dismissed', '');
    }
  }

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
  <title>{t('Find an item', 'Cari barang dapur')} | Bakul Bijak</title>
  <meta name="description" content={t('Find a PriceCatcher grocery item and compare recorded store prices by state or district.', 'Cari barang dapur daripada PriceCatcher dan bandingkan rekod harga mengikut negeri atau daerah.')} />
</svelte:head>

<svelte:window onkeydown={dismissTitleTooltip} />

<a href="#catalogue-results" class="skip-link">{t('Skip to items', 'Langkau ke senarai barang')}</a>
<AppHeader onhome={cancelSearchIntent} />

<main class="page-shell catalogue-shell" aria-busy={loading}>
  <form method="GET" action="/" class="catalogue-search-panel" aria-labelledby="catalogue-title" data-enhanced={enhanced} onsubmit={submitSearch}>
    <div class="catalogue-heading"><h1 id="catalogue-title">{t('Find an item', 'Cari barang dapur')}</h1></div>
    <div class="catalogue-search-controls">
      <div class="catalogue-search-row">
        <div class="catalogue-search-field"><label for="item-search">{t('Item name or code', 'Nama atau kod barang')}</label>
          <div class="catalogue-search-input"><Icon name="search" size={18} />
            <input id="item-search" name="q" type="search" value={displayedFilters.q} oninput={searchChanged} placeholder={t('e.g. tomato', 'cth. ayam')} maxlength="120" autocomplete="off" />
          </div>
        </div>
        <button type="submit" class="button primary catalogue-search-button">{t('Search items', 'Cari barang')}</button>
      </div>
      <div class="catalogue-scope">
        <div><label for="catalogue-district">{t('Compare in', 'Kawasan perbandingan')}</label>
          <DistrictSelect id="catalogue-district" {districts} value={displayedFilters.district} onchange={filterChanged} />
        </div>
        <p class="catalogue-as-of"><span>{t('As of', 'Setakat')}</span><time datetime={data.asOf}>{date(data.asOf, true)}</time></p>
      </div>
    </div>
    <details class="shop-settings catalogue-settings">
      <summary>{t('Date and category', 'Tarikh dan kategori')}{#if displayedFilters.category}<span> {categoryName(displayedFilters.category)}</span>{/if}</summary>
      <div class="catalogue-filters">
        <div><label for="catalogue-date">{t('Comparison date', 'Tarikh perbandingan')}</label><input id="catalogue-date" type="date" name="as_of" value={displayedFilters.as_of} max={data.today} required onchange={filterChanged} /></div>
        <div><label for="catalogue-category">{t('Category', 'Kategori')}</label>
          <CategorySelect {categories} value={displayedFilters.category} onchange={filterChanged} />
        </div>
      </div>
      <p class="catalogue-search-examples">{t('Try', 'Cuba')}
        {#each ['ayam', 'tomato', '1110'] as example (example)}<a href={catalogueUrl({ district: displayedFilters.district, as_of: displayedFilters.as_of, q: example, category: displayedFilters.category })} onclick={cancelSearchIntent}>{example}</a>{/each}
      </p>
    </details>
  </form>

  {#if loading}<div class="loading-indicator catalogue-loading" role="status">{t('Updating recorded items…', 'Mengemas kini senarai barang…')}</div>{/if}

  {#if searchPending}
    <div id="catalogue-results" class="catalogue-results-placeholder" aria-hidden="true"></div>
  {:else if data.invalidQuery}
    <section id="catalogue-results" class="notice error-notice" role="alert" aria-labelledby="catalogue-error-heading"><h2 id="catalogue-error-heading">{t('Check your item search', 'Semak carian anda')}</h2><p>{message(data.invalidQuery)}</p><a class="button secondary" href="/">{t('Reset search and filters', 'Tetapkan semula carian dan penapis')}</a></section>
  {:else if data.problem}
    <section id="catalogue-results" class="notice error-notice" role="alert" aria-labelledby="catalogue-error-heading"><h2 id="catalogue-error-heading">{t('Items are temporarily unavailable', 'Senarai barang tidak tersedia buat sementara')}</h2><p>{message(data.problem)}</p><a class="button primary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a></section>
  {:else if data.catalogue}
    {#if data.status?.status === 'stale'}
      <div class="notice freshness-notice" role="status"><strong>{t('The source observations are older than three days.', 'Rekod sumber melebihi tiga hari.')}</strong><p>{t('Latest recorded date', 'Tarikh rekod terkini')}: {date(data.status.max_observed_on, true)}. {t('Items remain available to explore, but stale prices do not enter fresh comparisons.', 'Anda masih boleh menyemak barang. Harga lama tidak dimasukkan dalam perbandingan terkini.')}</p></div>
    {/if}

    <section id="catalogue-results" class="catalogue-results-section" aria-labelledby="catalogue-results-heading">
      <div class="catalogue-results-heading">
        <h2 id="catalogue-results-heading">{data.catalogue.total} {t(`exact ${data.catalogue.total === 1 ? 'item' : 'items'}${data.q || data.category ? ' found' : ' in the pilot'}`, data.q || data.category ? 'barang sepadan ditemui' : 'barang dalam katalog')}</h2>
        <p>{t('Lowest recorded prices in', 'Rekod harga terendah di')} {district?.district ?? data.catalogue.district.district} {t('as of', 'setakat')} <time datetime={data.asOf}>{date(data.asOf, true)}</time>.</p>
      </div>
      {#if data.catalogue.items.length === 0}
        <div class="content-section empty-state catalogue-empty"><h3>{t('No exact items match these filters', 'Tiada barang sepadan dengan penapis ini')}</h3><p>{t('Try a source name such as ayam or tomato, enter an item code, or choose another category.', 'Cuba nama barang seperti ayam atau tomato, masukkan kod barang, atau pilih kategori lain.')}</p><a class="button secondary" href={clearUrl}>{t('Show all pilot items', 'Tunjukkan semua barang')}</a></div>
      {:else}
        {#each itemGroups as group (group.firstCode)}
          <div class="catalogue-group">
            <h3 class="catalogue-category" id={`category-${group.firstCode}`}><span>{categoryName(group.category)}</span></h3>
            <ul class="catalogue-list" aria-labelledby={`category-${group.firstCode}`}>
              {#each group.items as item (item.item_code)}
                {@const label = name(item)}
                <li>
                  <a class="catalogue-item" href={detailUrl(item)} data-testid="catalogue-item" onpointerover={restoreTitleTooltip}
                    onfocus={(event) => event.currentTarget.querySelector('.catalogue-title')?.removeAttribute('data-dismissed')}>
                    <div class="catalogue-item-identity">
                      <ItemPhoto media={item.image} itemName={label} />
                      <div class="catalogue-item-comparison">
                        <div class="catalogue-title">
                          {#key label}
                            <h4 {@attach watchTitle}>{label}</h4>
                            <span class="catalogue-title-tooltip" aria-hidden="true">{label}</span>
                          {/key}
                        </div>
                        <span class="catalogue-observation">
                          {#if item.last_observed_on}<time datetime={item.last_observed_on}>{t('Latest record', 'Rekod terkini')} {date(item.last_observed_on)}</time>{/if}
                          {#if item.status === 'available'}<span>{item.fresh_premise_count} {t(item.fresh_premise_count === 1 ? 'store' : 'stores', 'kedai')}</span>{/if}
                        </span>
                      </div>
                    </div>
                    <span class={['catalogue-unit-price', { 'catalogue-quote-available': item.lowest_price !== null }]}>
                      {#if item.status === 'available' && item.lowest_price !== null}
                        {@const [currency, amount] = formatMoney(item.lowest_price).split(' ')}
                        <strong class="catalogue-price"><span>{currency}</span> {amount}</strong>
                      {:else}
                        <strong class="catalogue-unavailable">{t('No recent price', 'Tiada harga terkini')}</strong>
                      {/if}
                      <span class="catalogue-quote-unit">{t('per', 'bagi')} {item.unit}</span>
                    </span>
                    <span class="catalogue-view-prices">{t('View prices', 'Lihat harga')}</span>
                  </a>
                  <div class="catalogue-basket-action"><AddToBasket {item} compact /></div>
                </li>
              {/each}
            </ul>
          </div>
        {/each}
        <div class="catalogue-result-notes">
          <p>{t(`Prices use observations up to ${data.catalogue.max_age_days} calendar days old.`, `Harga menggunakan rekod dalam tempoh ${data.catalogue.max_age_days} hari kalendar.`)}</p>
          {#if data.q || data.category}<a class="text-link" href={clearUrl}>{t('Clear search and category', 'Kosongkan carian dan kategori')}</a>{/if}
        </div>
        {#if data.backUrl || nextUrl}
          <nav class="catalogue-pagination" aria-label={t('Item pages', 'Halaman barang')}>
            <div>{#if data.backUrl}<a class="button secondary" href={data.backUrl} onclick={cancelSearchIntent}>{t('First page', 'Halaman pertama')}</a>{/if}</div>
            <span>{data.catalogue.items.length} {t(data.catalogue.items.length === 1 ? 'item on this page' : 'items on this page', 'barang pada halaman ini')}</span>
            <div>{#if nextUrl}<a class="button primary" href={nextUrl} onclick={cancelSearchIntent}>{t('Next page', 'Halaman seterusnya')}</a>{/if}</div>
          </nav>
        {/if}
        {#if photoCredits.length > 0}
          <details id="image-credits" class="image-credits catalogue-credits">
            <summary>{t('Photo credits', 'Kredit foto')} <span>{photoCredits.length} {t(photoCredits.length === 1 ? 'image' : 'images', 'foto')}</span></summary>
            <p>{t('Photos help you recognise items. Check the item name and unit for the exact match.', 'Foto membantu anda mengenali barang. Semak nama dan unit untuk padanan tepat.')}</p>
            <ul>{#each photoCredits as media (media.asset_id)}
              <li><strong>{media.title}</strong><span>{t('By', 'Oleh')} {media.author}.</span>
                <a href={media.source_url} target="_blank" rel="noreferrer">{t('Photo source', 'Sumber foto')}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>
                <a href={media.license_url} target="_blank" rel="noreferrer">{media.license_name}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>
                <span>{media.changes}</span>
              </li>
            {/each}</ul>
          </details>
        {/if}
      {/if}
    </section>
  {/if}

  <AboutPrices />
</main>

<ShopFooter />
