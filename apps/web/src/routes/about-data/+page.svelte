<script lang="ts">
  import {navigating, page} from '$app/state';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import DistrictSelect from '#lib/components/DistrictSelect.svelte';
  import {comparisonAreas} from '#lib/contracts.ts';
  import type {MethodologyData} from '#lib/server/methodology-data.ts';
  import {contextNavigationUrl} from '#lib/format.ts';
  import {languageTag, useLanguage} from '#lib/language.ts';
  const {current, t, date, message} = useLanguage();
  let {data}: {data: MethodologyData} = $props();
  const loading = $derived(navigating.to !== null);
  const coverageStatus = $derived(loading || data.invalidQuery || data.problems.source ? null : data.status);
  const retryUrl = $derived(contextNavigationUrl('/about-data', page.url.searchParams));
  const retryFields = $derived([...new URLSearchParams(retryUrl.split('?')[1] ?? '').entries()]);
  const freshShown = $derived(data.catalogue?.items.filter(item => item.status === 'available').length ?? 0);
  const districts = $derived(data.status ? comparisonAreas(data.status) : [
    { district_id: 'pilot-district-1', district: 'Johor Bahru', state: 'Johor' },
    { district_id: 'pilot-district-2', district: 'Kinta', state: 'Perak' },
  ]);
  const district = $derived(districts.find(row => row.district_id === data.districtId));
  function time(value: string): string { return Number.isNaN(Date.parse(value)) ? t("Timestamp unavailable", "Masa tidak tersedia") : new Intl.DateTimeFormat(languageTag(current()), {dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kuala_Lumpur'}).format(new Date(value)) + ' MYT'; }
</script>

<svelte:head><title>{t("Data and methodology", "Data dan kaedah")} | Bakul Bijak</title><meta name="description" content={t("Understand Bakul Bijak's exact grocery comparisons, dated PriceCatcher coverage and source attribution.", "Ketahui cara Bakul Bijak membandingkan harga, liputan PriceCatcher dan sumber data.")} /></svelte:head>
<a href="#methodology-content" class="skip-link">{t("Skip to methodology", "Langkau ke kaedah")}</a>
<AppHeader />
<main id="methodology-content" class="page-shell methodology-shell">
  <header class="methodology-intro">
    <h1>{t("Know what you’re comparing", "Fahami perkara yang anda bandingkan")}</h1>
    <p class="methodology-attribution">{t("Price observations come from KPDN and DOSM via data.gov.my, under CC BY 4.0. Bakul Bijak processes and presents these records independently.", "Rekod harga berasal daripada KPDN dan DOSM melalui data.gov.my di bawah CC BY 4.0. Bakul Bijak memproses dan memaparkan rekod ini secara bebas.")}</p>
    <a class="text-link" href="https://data.gov.my/data-catalogue/pricecatcher" target="_blank" rel="noreferrer">
      {t("Official PriceCatcher data", "Data rasmi PriceCatcher")}<span class="sr-only">{t(" (opens in a new tab)", " (dibuka dalam tab baharu)")}</span>
    </a>
  </header>

  <nav class="methodology-index" aria-label={t("On this page", "Pada halaman ini")}>
    <a href="#source-heading">{t("Coverage", "Liputan")}</a>
    <a href="#comparison-heading">{t("Comparisons", "Perbandingan")}</a>
  </nav>

  <section class="methodology-section" aria-labelledby="source-heading">
    <h2 id="source-heading" tabindex="-1">{t("Source freshness and coverage", "Tarikh rekod dan liputan sumber")}</h2>
    {#if coverageStatus}
      <dl class="methodology-facts methodology-status-summary">
        <div>
          <dt>{t('Latest source observation', 'Rekod sumber terkini')}</dt>
          <dd>
            {date(coverageStatus.max_observed_on, true)}
            <span>{coverageStatus.source_age_days} {t(`calendar ${coverageStatus.source_age_days === 1 ? 'day' : 'days'} old as of`, 'hari kalendar lalu setakat')} {date(coverageStatus.as_of, true)}</span>
          </dd>
        </div>
        <div>
          <dt>{t('Selected comparison date', 'Tarikh perbandingan dipilih')}</dt>
          <dd>
            {date(data.asOf, true)}
            {#if district}<span>{district.district}</span>{/if}
          </dd>
        </div>
        <div>
          <dt>{t('Last successful refresh job', 'Kemas kini terakhir yang berjaya')}</dt>
          <dd>{coverageStatus.last_successful_job_at ? time(coverageStatus.last_successful_job_at) : t('No successful job time supplied', 'Masa kemas kini tidak tersedia')}</dd>
        </div>
        <div>
          <dt>{t('Serving release published', 'Tarikh keluaran data diterbitkan')}</dt>
          <dd>{time(coverageStatus.published_at)}</dd>
        </div>
      </dl>
      {#if coverageStatus.status === 'stale'}
        <p class="methodology-warning" role="status">{t("The latest source observations are older than the freshness limit. Stale prices do not enter current comparisons.", "Rekod sumber terkini melebihi had masa. Harga lama tidak dimasukkan dalam perbandingan terkini.")}</p>
      {/if}
    {/if}
    <form method="GET" action="/about-data" class="methodology-source-form"><div><label for="methodology-district">{t("Coverage area", "Kawasan liputan")}</label>
      <DistrictSelect id="methodology-district" {districts} value={data.districtId} />
    </div><div><label for="methodology-date">{t("Comparison date", "Tarikh perbandingan")}</label><input id="methodology-date" name="as_of" type="date" value={data.asOf} max={data.today} required /></div>{#if data.status}<input type="hidden" name="release_id" value={data.status.release_id} />{/if}<button class="button secondary" type="submit">{t("Update coverage", "Kemas kini liputan")}</button></form>
    {#if loading}<p role="status" class="methodology-loading">{t("Updating source context…", "Mengemas kini maklumat sumber…")}</p>
    {:else if data.invalidQuery}<div class="methodology-notice" role="alert"><p>{message(data.invalidQuery)}</p><a class="button secondary" href="/about-data">{t("Reset coverage filters", "Tetapkan semula penapis liputan")}</a></div>
    {:else if data.problems.source}<div class="methodology-notice" role="status"><h3>{t("Source data is temporarily unavailable", "Data sumber tidak tersedia buat sementara")}</h3><p>{message(data.problems.source)}</p><form method="GET" action="/about-data" data-sveltekit-reload>{#each retryFields as [name, value] (name)}<input type="hidden" {name} {value} />{/each}<button type="submit" class="button secondary">{t("Retry source data", "Cuba muatkan semula data sumber")}</button></form></div>
    {:else if data.status}
      <p class="methodology-source-note">{t("A successful refresh job does not mean a new observation was available. Observation dates determine price freshness.", "Kemas kini yang berjaya mungkin menggunakan rekod sedia ada. Tarikh rekod menentukan sama ada harga masih terkini.")}</p>
      <h3 class="methodology-subheading">{district?.district ?? t("Selected area", "Kawasan dipilih")}</h3>
      {#if data.catalogue}<p>{t(`${data.catalogue.total} exact items in this release. ${freshShown} of ${data.catalogue.items.length} items shown have a store quote within ${data.catalogue.max_age_days} days of the comparison date.`, `${data.catalogue.total} barang dalam keluaran ini. ${freshShown} daripada ${data.catalogue.items.length} barang yang dipaparkan mempunyai rekod harga dalam tempoh ${data.catalogue.max_age_days} hari.`)}</p>{:else}<p class="methodology-warning">{message(data.problems.coverage)}</p>{/if}
      {#if data.storeLocations}<p>{t(`${data.storeLocations.verified_count} of ${data.storeLocations.total_stores} stores have verified locations. ${data.storeLocations.estimated_count} have estimated locations. ${data.storeLocations.excluded_count} are excluded from nearby comparisons.`, `${data.storeLocations.verified_count} daripada ${data.storeLocations.total_stores} kedai mempunyai lokasi yang disahkan. ${data.storeLocations.estimated_count} mempunyai lokasi anggaran. ${data.storeLocations.excluded_count} kedai dikecualikan daripada perbandingan berdekatan.`)}</p>{:else}<p class="methodology-warning">{message(data.problems.locations)}</p>{/if}
      <details class="methodology-disclosure"><summary>{t('Release and validation details', 'Butiran keluaran dan pengesahan')}</summary><p class="methodology-id">{t('Release', 'Keluaran')} {data.status.release_id}</p><p>{t(`${data.status.row_count} serving observations. ${data.status.pilot_quarantined} pilot rows quarantined; ${data.status.unresolved_item_rows} unresolved item rows remain excluded.`, `${data.status.row_count} rekod tersedia. ${data.status.pilot_quarantined} rekod dikuarantin dan ${data.status.unresolved_item_rows} rekod tanpa padanan barang dikecualikan.`)}</p><p>{t('Price rules', 'Peraturan harga')}: {data.status.rules_version}. {t('Districts covered', 'Daerah diliputi')}: {data.status.districts.map(place => place.district).join(', ')}.</p></details>
    {/if}
  </section>

  <section class="methodology-section" aria-labelledby="comparison-heading">
    <h2 id="comparison-heading" tabindex="-1">{t("How comparisons work", "Cara perbandingan dibuat")}</h2>
    <p class="methodology-reading-note">{t("Recorded grocery prices need exact identities, dates and clear coverage so you know what each figure represents.", "Perbandingan harga memerlukan padanan barang yang tepat, tarikh rekod dan liputan yang jelas supaya setiap angka mudah difahami.")}</p>
    <dl class="comparison-definitions">
      <div><dt>{t("Exact item and quoted unit", "Padanan barang dan unit harga")}</dt><dd>{t("Item code, source description and quoted unit stay together. Different brands, grades or pack sizes are not silently substituted. Quantities count those quoted units.", "Kod barang, keterangan sumber dan unit harga dikekalkan bersama. Jenama, gred dan saiz pek mesti sepadan. Kuantiti dikira mengikut unit tersebut.")}</dd></div>
      <div><dt>{t("Fresh, dated prices", "Harga terkini dengan tarikh rekod")}</dt><dd>{t("Only validated observations up to seven calendar days old enter a comparison. Missing and invalid prices stay unknown; they never become RM0.", "Perbandingan hanya menggunakan rekod sah dalam tempoh tujuh hari kalendar. Harga yang tiada atau tidak sah dianggap tidak diketahui.")}</dd></div>
      <div><dt>{t("Complete and partial baskets", "Bakul lengkap dan separa")}</dt><dd>{t("Only stores with every requested item enter the complete-total ranking. Partial stores show coverage and a labelled subtotal, with missing items still unknown.", "Hanya kedai dengan harga bagi semua barang dimasukkan dalam kedudukan jumlah lengkap. Kedai dengan liputan separa menunjukkan subjumlah dan barang tanpa harga.")}</dd></div>
      <div><dt>{t("Item-by-item minimum", "Harga minimum setiap barang")}</dt><dd>{t("The theoretical minimum may combine stores. It excludes travel, delivery costs, unrecorded promotions and stock availability, and is not an optimal shopping route.", "Anggaran minimum boleh menggabungkan beberapa kedai. Anggaran ini tidak mengambil kira perjalanan, penghantaran, promosi tanpa rekod atau stok.")}</dd></div>
      <div><dt>{t("Recorded price history", "Sejarah harga direkod")}</dt><dd>{t("Observed history summarises the daily median of whichever eligible stores were recorded that day. Days without observations remain gaps. Price forecasting was evaluated offline and retired because validation did not meet the promotion threshold.", "Sejarah harga merumuskan median harian daripada kedai yang direkod pada hari tersebut. Hari tanpa rekod kekal sebagai ruang kosong. Ramalan harga telah dinilai di luar talian dan ditamatkan kerana penilaian tidak memenuhi syarat kelulusan.")}</dd></div>
    </dl>
    <details class="methodology-disclosure"><summary>{t("Nearby distances and reference images", "Jarak kedai berdekatan dan foto rujukan")}</summary><p>{t("Nearby filters use straight-line distance within the selected area. Some store locations are estimated from addresses. Directions are available for verified locations in the current comparison.", "Penapis berdekatan menggunakan jarak garis lurus dalam kawasan pilihan. Sesetengah lokasi kedai dianggarkan berdasarkan alamat. Panduan arah tersedia untuk lokasi yang disahkan dalam perbandingan semasa.")}</p><p>{t("Illustrative item photos do not verify origin, variety, grade, size or pack count. Store logos identify reviewed source branches and imply no affiliation or endorsement. Photo and artwork credits are disclosed beside their use.", "Foto ilustrasi tidak mengesahkan asal, varieti, gred, saiz atau bilangan dalam pek. Logo hanya mengenal pasti cawangan yang disemak. Kredit foto dan karya grafik dipaparkan bersama bahan tersebut.")}</p></details>
  </section>
</main>
<ShopFooter />

<style>
  .methodology-shell {
    max-inline-size: 54rem;
  }

  .methodology-intro {
    margin-block: var(--space-3) var(--space-4);
  }

  .methodology-intro h1 {
    font-size: clamp(var(--text-3xl), 5.5vw, var(--text-5xl));
    letter-spacing: -.035em;
  }

  .methodology-intro .methodology-attribution {
    margin-block-start: var(--space-3);
    font-size: var(--text-base);
    line-height: 1.6;
  }

  .methodology-intro > a {
    margin-block-start: var(--space-1);
  }

  .methodology-index {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border: 1px solid var(--control-border);
    background: var(--paper);
  }

  .methodology-index a {
    display: grid;
    place-items: center;
    min-block-size: var(--tap-target);
    padding: var(--space-1);
    color: var(--brand-green);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    text-align: center;
    text-decoration: none;
    overflow-wrap: anywhere;
  }

  .methodology-index a + a {
    border-inline-start: 1px solid var(--control-border);
  }

  .methodology-index a:focus-visible {
    outline-offset: -3px;
  }

  @media (hover: hover) and (pointer: fine) {
    .methodology-index a:hover {
      background: var(--surface-selected);
      text-decoration: underline;
      text-underline-offset: .2em;
    }
  }

  .methodology-index + .methodology-section {
    border-block-start: 0;
  }

  #source-heading, #comparison-heading {
    scroll-margin-block-start: var(--space-4);
  }

  .methodology-status-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1px;
    margin-block: 0 var(--space-4);
    border: 1px solid var(--line);
    background: var(--line);
  }

  .methodology-status-summary > div {
    padding: var(--space-3);
    background: var(--paper);
  }

  .methodology-status-summary > div:first-child {
    background: var(--brand-yellow);
  }

  .methodology-status-summary > div:first-child dt,
  .methodology-status-summary > div:first-child dd > span {
    color: var(--ink);
  }

  .methodology-status-summary dd {
    font-variant-numeric: tabular-nums;
    line-height: 1.4;
  }

  .methodology-source-form > div {
    min-inline-size: 0;
  }

  .methodology-source-form :global(select),
  .methodology-source-form input[type='date'] {
    max-inline-size: 100%;
  }

  .methodology-reading-note {
    margin-block-end: var(--space-5);
  }

  @media (min-width: 48rem) {
    .methodology-status-summary {
      grid-template-columns: repeat(4, minmax(0, 1fr));
    }

    .methodology-status-summary > div {
      padding: var(--space-4);
    }
  }
</style>
