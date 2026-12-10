<script lang="ts">
  import { navigating, page } from '$app/state';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import AboutPrices from '#lib/components/AboutPrices.svelte';
  import ItemPhoto from '#lib/components/ItemPhoto.svelte';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import AddToBasket from '#lib/components/AddToBasket.svelte';
  import PriceHistory from '#lib/components/PriceHistory.svelte';
  import StorePrices from '#lib/components/StorePrices.svelte';
  import ForecastPanel from '#lib/components/ForecastPanel.svelte';
  import DistrictSelect from '#lib/components/DistrictSelect.svelte';
  import Icon from '#lib/components/Icon.svelte';
  import type { ItemScreenData } from '#lib/contracts.ts';
  import { formatMoney, itemUrl } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date, message } = useLanguage();

  let { data }: { data: ItemScreenData } = $props();
  const item = $derived(data.prices?.item ?? data.history?.item ?? data.forecast?.item);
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

<a href="#main-content" class="skip-link">{t('Skip to prices', 'Langkau ke harga')}</a>
<AppHeader />

<main id="main-content" class="page-shell item-shell" aria-busy={loading}>
  {#if loading}<div class="loading-indicator" role="status">{t('Updating recorded prices…', 'Mengemas kini rekod harga…')}</div>{/if}
  <a class="catalogue-back" href={data.catalogueUrl ?? '/'}>{t('Back to items', 'Kembali ke senarai barang')}</a>

  {#if data.invalidQuery}
    <div class="notice error-notice" role="alert"><h1>{t('Check your comparison', 'Semak perbandingan anda')}</h1><p>{message(data.invalidQuery)}</p><a class="text-link" href="/items/1">{t('Return to standard chicken', 'Kembali ke ayam bersih standard')}</a></div>
  {:else if data.problems.status}
    <div class="notice error-notice" role="alert"><h1>{t('Recorded prices are temporarily unavailable', 'Rekod harga tidak tersedia buat sementara')}</h1><p>{message(data.problems.status)}</p><a class="button primary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a></div>
  {:else}
    {#if data.status?.status === 'stale'}
      <div class="notice freshness-notice" role="status"><strong>{t('The source observations are older than three days.', 'Rekod sumber melebihi tiga hari.')}</strong><p>{t('Last recorded', 'Rekod terakhir pada')} {date(data.status.max_observed_on, true)}. {t('See earlier prices in the history.', 'Lihat harga terdahulu dalam sejarah harga.')}</p></div>
    {/if}

    <section class={['product-overview', item && 'product-overview-with-photo']} aria-labelledby="item-heading">
      <div class="product-copy">
        <h1 id="item-heading" class={{ 'long-source-title': title.length > 26 }}>{title}</h1>
        {#if item && !lowest}<p class="unit-tag">{item.unit}</p>{/if}
        <p class="product-description"><strong>{district?.district ?? t('Selected area', 'Kawasan dipilih')}</strong> · {t('As of', 'Setakat')} <time datetime={data.asOf}>{date(data.asOf, true)}</time></p>
      </div>
      {#if item}<div class="detail-item-photo"><ItemPhoto media={item.image} itemName={title} size="detail" /></div>{/if}

      {#if lowest && data.prices}
        <aside class="price-label" aria-label={t('Lowest eligible recorded price', 'Harga terendah yang layak dibandingkan')}>
          <span class="price-label-title">{t('Lowest recorded price', 'Rekod harga terendah')}</span>
          <div class="hero-unit-price"><strong class="hero-price">{formatMoney(lowest.price)}</strong><span class="price-unit">{t('per', 'bagi')} {data.prices.item.unit}</span></div>
          <div class="quote-observation">
            <p class="label-store">{lowest.premise}</p>
            <p class="label-date">{t('Recorded', 'Direkod pada')} <time datetime={lowest.observed_on}>{date(lowest.observed_on, true)}</time></p>
          </div>
        </aside>
      {:else}
        <aside class={['price-label unavailable-label', { 'price-load-error': Boolean(data.problems.prices) }]}>
          <span class="price-label-title">{t('Recorded price comparison', 'Perbandingan rekod harga')}</span>
          <h2>{data.problems.prices ? t('Prices could not be loaded', 'Harga tidak dapat dimuatkan') : t('No fresh price available', 'Tiada harga terkini')}</h2>
          <p>{message(data.problems.prices) ?? t('No eligible store observation is available within three days of this comparison date.', 'Tiada rekod harga kedai yang layak dalam tempoh tiga hari dari tarikh perbandingan ini.')}</p>
          <a href="#price-history">{t('Explore recorded history', 'Lihat sejarah harga')}</a>
        </aside>
      {/if}
      {#if item}
        <div class="item-quick-actions">
          <div class="detail-basket-action"><AddToBasket {item} /></div>
          {#if lowest && data.prices}
            <a class="button primary store-compare-action" href="#store-prices">
              {t('Compare', 'Bandingkan')} {data.prices.total} {t(data.prices.total === 1 ? 'store' : 'stores', 'kedai')}
              <Icon name="arrow-down" />
            </a>
          {/if}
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
  {/if}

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

  {#if !data.invalidQuery && !data.problems.status}
    <section id="store-prices" class="content-section" aria-labelledby="stores-heading">
      <div class="section-heading store-section-heading"><h2 id="stores-heading">{t('Recorded store prices', 'Rekod harga kedai')}</h2><span class="eligibility-note"><span aria-hidden="true"></span>{t('Within three calendar days', 'Dalam tempoh tiga hari kalendar')}</span></div>
      {#if data.prices && data.prices.prices.length > 0}
        {#key `${data.districtId}-${data.asOf}`}<StorePrices prices={data.prices} />{/key}
      {:else}<div class="empty-state"><h3>{data.problems.prices ? t('Store prices could not be loaded', 'Harga kedai tidak dapat dimuatkan') : t('No eligible store prices for this date', 'Tiada harga kedai yang layak bagi tarikh ini')}</h3><p>{message(data.problems.prices) ?? t('Choose another area or date, or check the price history below.', 'Pilih kawasan atau tarikh lain, atau lihat sejarah harga di bawah.')}</p>{#if data.problems.prices}<a class="button secondary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a>{/if}</div>{/if}
      <p class="store-caveat">{t('Prices, stock and promotions at the store may differ from the recorded observations.', 'Harga, stok dan promosi di kedai mungkin berbeza daripada maklumat dalam rekod.')}</p>
    </section>

    <section id="price-history" class="content-section history-section" aria-labelledby="history-heading">
      <div class="section-heading"><div><h2 id="history-heading">{t('Price history', 'Sejarah harga')}</h2><p>{t('Daily recorded medians in', 'Median harga harian di')} {district?.district}.</p></div>
        <nav class="range-controls" aria-label={t('History window', 'Tempoh sejarah harga')}>
          {#each [7, 30] as days (days)}<a href={itemUrl(data.itemCode, data.districtId, days, data.asOf, browseState) + '#price-history'} aria-current={data.days === days ? 'true' : undefined}>{days} {t('days', 'hari')}</a>{/each}
        </nav>
      </div>
      {#if data.history}
        {#key `${data.districtId}-${data.asOf}-${data.days}`}<PriceHistory history={data.history} />{/key}
      {:else}<div class="empty-state" role="status"><h3>{t('History is temporarily unavailable', 'Sejarah harga tidak tersedia buat sementara')}</h3><p>{message(data.problems.history)}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>{t('Try again', 'Cuba lagi')}</a></div>{/if}
    </section>

    <ForecastPanel forecast={data.forecast} problem={data.problems.forecast} {loading} {retryUrl} />
  {/if}

  <AboutPrices />
</main>

<ShopFooter />

<style>
  .product-overview {
    gap: 0;
    border: 1px solid var(--line);
    background: var(--paper);
  }
  .product-overview-with-photo {
    --item-photo-size: 80px;
    grid-template-columns: calc(var(--item-photo-size) + var(--space-5)) minmax(0, 1fr);
  }
  .product-copy { min-width: 0; padding: var(--space-3); }
  .product-overview-with-photo .product-copy { padding-inline-start: 0; }
  .product-copy h1 { font-size: var(--text-3xl); font-weight: var(--weight-strong); }
  .product-copy h1.long-source-title { font-size: var(--text-2xl); }
  .product-description { margin-top: var(--space-1); }
  .product-description time { white-space: nowrap; }
  .detail-item-photo {
    align-self: start;
    margin: var(--space-3) var(--space-2) var(--space-3) var(--space-3);
    min-height: var(--item-photo-size);
  }
  .detail-item-photo :global(.item-photo-frame) { border-radius: 0; }

  .price-label {
    border-radius: 0;
    border-block: 1px solid var(--line);
    padding: var(--space-3);
  }
  .price-label::after { content: none; }
  .hero-price { font-size: var(--text-4xl); }
  .price-unit { min-width: 0; overflow-wrap: anywhere; }
  .label-date { font-size: var(--text-sm); }
  .label-date time { white-space: nowrap; }
  .unavailable-label p {
    margin-top: var(--space-1);
    font-size: var(--text-sm);
    line-height: 1.5;
    color: var(--ink);
  }
  .price-label.price-load-error { background: var(--error-surface); border-color: var(--error-ink); color: var(--error-ink); }

  .item-quick-actions {
    align-items: stretch;
    padding: var(--space-2) var(--space-3);
    gap: var(--space-2);
    text-align: center;
  }
  .item-quick-actions > * { flex: 1; min-width: 0; }
  .detail-basket-action :global(.button), .item-quick-actions > .store-compare-action {
    min-height: var(--tap-target);
    padding: var(--space-2);
    font-size: var(--text-base);
  }
  .detail-basket-action :global(.button) { width: 100%; }
  .store-compare-action :global(svg) { flex-shrink: 0; }

  @media (max-width: 650px) {
    .detail-basket-action :global(.add-basket-control) { display: flex; flex-direction: column; height: 100%; }
    .detail-basket-action :global(.button) { flex: 1; }
  }

  .content-section { border-radius: 0; }
  .range-controls, .range-controls a { border-radius: 0; }

  @media (min-width: 651px) {
    .product-overview {
      padding: var(--space-4);
      gap: var(--space-3) var(--space-4);
    }
    .product-overview-with-photo { grid-template-columns: var(--detail-photo-column) minmax(0, 1fr); }
    .product-copy { padding: 0; }
    .product-copy h1, .product-copy h1.long-source-title { font-size: var(--text-5xl); }
    .detail-item-photo { align-self: stretch; margin: 0; min-height: var(--detail-photo-column); }
    .price-label { border: 1px solid var(--line); }
    .hero-price { font-size: var(--text-5xl); }
    .item-quick-actions { padding: 0; }
    .item-quick-actions > .store-compare-action { padding-inline: var(--space-4); }
  }
</style>
