<script lang="ts">
  import { navigating, page } from '$app/state';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import AboutPrices from '#lib/components/AboutPrices.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import AddToBasket from '#lib/components/AddToBasket.svelte';
  import PriceHistory from '#lib/components/PriceHistory.svelte';
  import StorePrices from '#lib/components/StorePrices.svelte';
  import DistrictSelect from '#lib/components/DistrictSelect.svelte';
  import type { ItemScreenData } from '#lib/contracts.ts';
  import { formatMoney, itemUrl } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date, message } = useLanguage();

  let { data }: { data: ItemScreenData } = $props();
  const item = $derived(data.prices?.item ?? data.history?.item);
  const title = $derived(item ? name(item) : t('Catalogue item', 'Barang dalam katalog'));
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
  <title>{title} · {t('Recorded prices in', 'Rekod harga di')} {district?.district ?? t('your area', 'kawasan anda')} | Bakul Bijak</title>
  <meta name="description" content={t('Compare recorded grocery prices and see price history in your area.', 'Bandingkan rekod harga barang dapur dan lihat sejarah harga di kawasan anda.')} />
</svelte:head>

{#snippet comparisonSettings()}
  <details class="shop-settings item-settings" open={Boolean(data.invalidQuery)}>
    <summary>{t('Comparison settings', 'Tetapan perbandingan')}</summary>
    <form method="GET" class="comparison-controls">
      <div><label for="district">{t('Compare in', 'Kawasan perbandingan')}</label>
        <DistrictSelect id="district" districts={data.districts} value={data.districtId} />
      </div>
      <div><label for="comparison-date">{t('Comparison date', 'Tarikh perbandingan')}</label><input id="comparison-date" type="date" name="as_of" value={data.asOf} max={data.today} required /></div>
      <input type="hidden" name="days" value={data.days} />
      {#if browseState.q}<input type="hidden" name="q" value={browseState.q} />{/if}
      {#if browseState.category}<input type="hidden" name="category" value={browseState.category} />{/if}
      {#if browseState.release_id}<input type="hidden" name="release_id" value={browseState.release_id} />{/if}
      <button class="button secondary" type="submit">{t('Update comparison', 'Kemas kini perbandingan')}</button>
    </form>
  </details>
{/snippet}

<a href="#main-content" class="skip-link">{t('Skip to prices', 'Langkau ke harga')}</a>
<AppHeader />

<main id="main-content" class="page-shell item-shell" aria-busy={loading}>
  {#if loading}<div class="loading-indicator" role="status">{t('Updating recorded prices…', 'Mengemas kini rekod harga…')}</div>{/if}
  <a class="catalogue-back" href={data.catalogueUrl ?? '/'}>{t('Back to items', 'Kembali ke senarai barang')}</a>

  {#if data.invalidQuery}
    <div class="notice error-notice" role="alert"><h1>{t('Check your comparison', 'Semak perbandingan anda')}</h1><p>{message(data.invalidQuery)}</p><a class="text-link" href="/items/1">{t('Return to standard chicken', 'Kembali ke ayam bersih standard')}</a></div>
    {@render comparisonSettings()}
  {:else if data.problems.status}
    <div class="notice error-notice" role="alert"><h1>{t('Recorded prices are temporarily unavailable', 'Rekod harga tidak tersedia buat sementara')}</h1><p>{message(data.problems.status)}</p><a class="button primary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a></div>
    {@render comparisonSettings()}
  {:else}
    {#if data.status?.status === 'stale'}
      <div class="notice freshness-notice" role="status"><strong>{t('The source observations are older than seven days.', 'Rekod sumber melebihi tujuh hari.')}</strong><p>{t('Last recorded', 'Rekod terakhir pada')} {date(data.status.max_observed_on, true)}. {t('See earlier prices in the history.', 'Lihat harga terdahulu dalam sejarah harga.')}</p></div>
    {/if}

    <div class="item-workspace">
      <div class="item-profile">
        <section class={['product-overview', item && 'product-overview-with-photo']} aria-labelledby="item-heading">
          <div class="product-copy">
            <h1 id="item-heading" class={{ 'long-source-title': title.length > 26 }}>{title}</h1>
            {#if item}<p class="item-unit"><span>{t('Quoted unit', 'Unit harga')}</span> <strong class="unit-tag">{item.unit}</strong></p>{/if}
            <p class="product-description"><strong>{district?.district ?? t('Selected area', 'Kawasan dipilih')}</strong>
              <span>{t('As of', 'Setakat')} <time datetime={data.asOf}>{date(data.asOf, true)}</time></span>
            </p>
          </div>
          {#if item}
            <div class="detail-item-photo"><ItemPhoto media={item.image} itemName={title} size="detail" /></div>
            <div class="item-quick-actions">
              {#if lowest && data.prices}
                <a class="button primary store-compare-action" href="#store-prices">
                  {t('Compare', 'Bandingkan')} {data.prices.total} {t(data.prices.total === 1 ? 'store' : 'stores', 'kedai')}
                </a>
              {/if}
              <div class="detail-basket-action"><AddToBasket {item} compact /></div>
            </div>
          {/if}
        </section>
        {#if item}
          <details class="shop-settings item-source-details">
            <summary>{t('Item details', 'Butiran barang')}</summary>
            {#if item.item !== title}<p lang="ms-MY">{item.item}</p>{/if}
            <p>{t('PriceCatcher item code', 'Kod barang PriceCatcher')} {item.item_code}</p>
            {#if item.image}
              {#if item.image.kind === 'illustrative_photo'}
                <p class="item-photo-note">{t('Illustrative photo. Origin, variety, grade, size and pack count are not verified by the image.', 'Foto ilustrasi. Foto ini tidak mengesahkan asal, varieti, gred, saiz atau bilangan dalam pek.')}</p>
              {/if}
              <p class="item-photo-credit">“{item.image.title}” {t('by', 'oleh')} {item.image.author}.
                <a href={item.image.source_url} target="_blank" rel="noreferrer">{t('Photo source', 'Sumber foto')}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>.
                <a href={item.image.license_url} target="_blank" rel="noreferrer">{item.image.license_name}<span class="sr-only"> {t('(opens in a new tab)', '(dibuka dalam tab baharu)')}</span></a>.
                {item.image.changes}
              </p>
            {/if}
          </details>
        {/if}
      </div>

      <section id="store-prices" class="content-section" aria-labelledby="stores-heading">
        <div class="section-heading store-section-heading"><h2 id="stores-heading">{t('Recorded store prices', 'Rekod harga kedai')}</h2><span class="eligibility-note"><span aria-hidden="true"></span>{t('Within seven calendar days', 'Dalam tempoh tujuh hari kalendar')}</span></div>
        {#if lowest && data.prices}
          <div class="price-label">
            <div class="quote-observation">
              <h3 class="price-label-title">{t('Lowest recorded price', 'Rekod harga terendah')}</h3>
              <p class="label-store">{lowest.premise}</p>
              <p class="label-date">{t('Recorded', 'Direkod pada')} <time datetime={lowest.observed_on}>{date(lowest.observed_on, true)}</time></p>
            </div>
            <div class="hero-unit-price"><strong class="hero-price">{formatMoney(lowest.price)}</strong><span class="price-unit">{t('per', 'bagi')} {data.prices.item.unit}</span></div>
          </div>
        {:else}
          <div class={['price-label unavailable-label', { 'price-load-error': Boolean(data.problems.prices) }]}>
            <h3>{data.problems.prices ? t('Store prices could not be loaded', 'Harga kedai tidak dapat dimuatkan') : t('No fresh price available', 'Tiada harga terkini')}</h3>
            <p>{message(data.problems.prices) ?? t('No eligible store observation is available within seven days of this comparison date.', 'Tiada rekod harga kedai yang layak dalam tempoh tujuh hari dari tarikh perbandingan ini.')}</p>
            <div class="quote-recovery">
              {#if data.problems.prices}<a class="text-link" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a>{/if}
              <a class="text-link" href="#price-history">{t('Explore recorded history', 'Lihat sejarah harga')}</a>
            </div>
          </div>
        {/if}
        {@render comparisonSettings()}
        {#if lowest && data.prices}
          {#key `${data.districtId}-${data.asOf}`}<StorePrices prices={data.prices} />{/key}
        {/if}
        <p class="store-caveat">{t('Prices, stock and promotions at the store may differ from the recorded observations.', 'Harga, stok dan promosi di kedai mungkin berbeza daripada maklumat dalam rekod.')}</p>
      </section>
    </div>

    <section id="price-history" class="content-section history-section" aria-labelledby="history-heading">
      <div class="section-heading"><div><h2 id="history-heading">{t('Price history', 'Sejarah harga')}</h2><p>{t('Daily recorded medians in', 'Median harga harian di')} {district?.district ?? data.history?.district.district ?? t('your area', 'kawasan anda')}.</p></div>
        <nav class="range-controls" aria-label={t('History window', 'Tempoh sejarah harga')}>
          {#each [7, 30] as days (days)}<a href={itemUrl(data.itemCode, data.districtId, days, data.asOf, browseState) + '#price-history'} aria-current={data.days === days ? 'true' : undefined}>{days} {t('days', 'hari')}</a>{/each}
        </nav>
      </div>
      {#if data.history}
        {#key `${data.districtId}-${data.asOf}-${data.days}`}<PriceHistory history={data.history} />{/key}
      {:else}<div class="empty-state" role="status"><h3>{t('History is temporarily unavailable', 'Sejarah harga tidak tersedia buat sementara')}</h3><p>{message(data.problems.history)}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a></div>{/if}
    </section>
  {/if}

  <AboutPrices />
</main>

<ShopFooter />

<style>
  .item-shell { max-width: 1184px; }
  .item-workspace {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);
    align-items: start;
    margin: var(--space-2) 0 var(--section-gap);
  }
  .product-overview {
    --item-photo-size: 4rem;
    gap: var(--space-3);
    margin: 0;
  }
  .product-overview-with-photo { grid-template-columns: var(--item-photo-size) minmax(0, 1fr); }
  .product-copy { min-width: 0; }
  .product-copy h1 { font-size: var(--text-3xl); font-weight: var(--weight-strong); }
  .product-copy h1.long-source-title { font-size: var(--text-2xl); }
  .item-unit { margin-top: var(--space-1); font-size: var(--text-sm); }
  .item-unit > span { color: var(--muted); font-weight: var(--weight-medium); }
  .product-description {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-05) var(--space-2);
    margin-top: var(--space-1);
    overflow-wrap: anywhere;
  }
  .detail-item-photo { grid-area: 1 / 1; width: var(--item-photo-size); min-height: 0; aspect-ratio: 1; align-self: start; }
  .detail-item-photo :global(.item-photo-frame) { border-radius: 0; }
  .detail-item-photo :global(.item-photo-frame img) { object-fit: contain; }
  .product-overview > .item-quick-actions { display: flex; align-items: start; gap: var(--space-2); }
  .item-quick-actions > .store-compare-action { flex: 1 1 9rem; text-align: center; }
  .detail-basket-action { max-width: 100%; }
  .detail-basket-action :global(.button), .item-quick-actions > .store-compare-action {
    min-height: var(--tap-target);
    padding: var(--space-2) var(--space-3);
    font-size: var(--text-base);
  }
  .item-source-details { margin: var(--space-2) 0 0; border-bottom: 1px solid var(--line); }
  .item-source-details :global(a) { overflow-wrap: anywhere; }

  #store-prices { min-width: 0; margin: 0; padding: var(--section-padding); }
  .store-section-heading { margin-bottom: var(--space-3); }
  .eligibility-note { white-space: normal; }
  .price-label {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 42%);
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 0;
    background: var(--paper);
  }
  .quote-observation {
    display: grid;
    align-content: center;
    gap: var(--space-05);
    padding: var(--space-3);
    min-width: 0;
  }
  .price-label-title { margin: 0; color: var(--muted); }
  .label-store { color: var(--ink); }
  .label-date { color: var(--muted); }
  .label-date time { white-space: nowrap; }
  .hero-unit-price {
    display: grid;
    align-content: center;
    gap: var(--space-05);
    min-width: 0;
    margin: 0;
    padding: var(--space-3);
    background: var(--brand-yellow);
  }
  .hero-price { font-size: var(--text-xl); }
  .price-unit { min-width: 0; overflow-wrap: anywhere; }
  .unavailable-label { display: block; padding: var(--space-3); background: var(--surface-selected); }
  .unavailable-label h3 { font-weight: var(--weight-strong); }
  .unavailable-label p {
    margin-top: var(--space-1);
    font-size: var(--text-sm);
    line-height: 1.5;
    color: var(--ink);
  }
  .price-label.price-load-error { background: var(--error-surface); border-color: var(--error-ink); color: var(--error-ink); }
  .quote-recovery { display: flex; gap: 0 var(--space-3); flex-wrap: wrap; }

  .item-settings { margin: var(--space-2) 0 0; }
  .item-settings .comparison-controls {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
    align-items: end;
  }
  .item-settings .comparison-controls > :is(div, button) { width: 100%; min-width: 0; }
  @container item-settings (min-width: 380px) {
    .item-settings .comparison-controls { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .item-settings .comparison-controls > div:first-child { grid-column: 1 / -1; }
  }
  @container item-settings (min-width: 620px) {
    .item-settings .comparison-controls { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) auto; }
    .item-settings .comparison-controls > div:first-child { grid-column: auto; }
  }

  @media (min-width: 651px) {
    .product-overview { --item-photo-size: 5rem; }
    .product-copy h1, .product-copy h1.long-source-title { font-size: var(--text-4xl); }
    .price-label { grid-template-columns: minmax(0, 1fr) minmax(9rem, 28%); }
    .hero-price { font-size: var(--text-3xl); }
  }
  @media (min-width: 960px) {
    .item-workspace { grid-template-columns: minmax(14rem, 1fr) minmax(0, 2.75fr); gap: var(--space-7); }
    .product-overview { --item-photo-size: 8rem; }
    .product-overview-with-photo { grid-template-columns: minmax(0, 1fr); }
    .product-overview-with-photo > .product-copy { grid-column: 1; }
  }
</style>
