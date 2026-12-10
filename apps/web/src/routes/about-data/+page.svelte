<script lang="ts">
  import {navigating, page} from '$app/state';
  import AppHeader from '#lib/components/AppHeader.svelte';
  import ShopFooter from '#lib/components/ShopFooter.svelte';
  import PerformanceMetrics from '#lib/components/PerformanceMetrics.svelte';
  import DistrictSelect from '#lib/components/DistrictSelect.svelte';
  import {comparisonAreas} from '#lib/contracts.ts';
  import type {MethodologyData} from '#lib/server/methodology-data.ts';
  import {contextNavigationUrl} from '#lib/format.ts';
  import {languageTag, useLanguage} from '#lib/language.ts';
  const {current, t, name, date, message} = useLanguage();
  let {data}: {data: MethodologyData} = $props();
  const loading = $derived(navigating.to !== null);
  const coverageStatus = $derived(loading || data.invalidQuery || data.problems.source ? null : data.status);
  const report = $derived(loading ? null : data.performance?.report ?? null);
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

<svelte:head><title>{t("Data, methodology and model performance", "Data, kaedah dan prestasi model")} | Bakul Bijak</title><meta name="description" content={t("Understand Bakul Bijak's exact grocery comparisons, dated PriceCatcher coverage and prepared model-evaluation results.", "Ketahui cara Bakul Bijak membandingkan harga, liputan PriceCatcher dan keputusan penilaian model.")} /></svelte:head>
<a href="#methodology-content" class="skip-link">{t("Skip to methodology", "Langkau ke kaedah")}</a>
<AppHeader />
<main id="methodology-content" class="page-shell methodology-shell">
  <header class="methodology-intro">
    <h1>{t("Know what you’re comparing", "Fahami perkara yang anda bandingkan")}</h1>
    <p class="methodology-attribution">{t("Price observations come from KPDN and DOSM via data.gov.my, under CC BY 4.0. Bakul Bijak’s transformations and model evaluation are independent.", "Rekod harga berasal daripada KPDN dan DOSM melalui data.gov.my di bawah CC BY 4.0. Bakul Bijak memproses data dan menilai model secara bebas.")}</p>
    <a class="text-link" href="https://data.gov.my/data-catalogue/pricecatcher" target="_blank" rel="noreferrer">
      {t("Official PriceCatcher data", "Data rasmi PriceCatcher")}<span class="sr-only">{t(" (opens in a new tab)", " (dibuka dalam tab baharu)")}</span>
    </a>
  </header>

  <nav class="methodology-index" aria-label={t("On this page", "Pada halaman ini")}>
    <a href="#source-heading">{t("Coverage", "Liputan")}</a>
    <a href="#comparison-heading">{t("Comparisons", "Perbandingan")}</a>
    <a href="#model-performance">{t("Evaluation", "Penilaian")}</a>
  </nav>

  <section class="methodology-section" aria-labelledby="source-heading">
    <h2 id="source-heading" tabindex="-1">{t("Source freshness and pilot coverage", "Tarikh rekod dan liputan sumber")}</h2>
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
    {#if loading}<p role="status" class="methodology-loading">{t("Updating source context and evaluation status…", "Mengemas kini maklumat sumber dan status penilaian…")}</p>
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
    <p class="methodology-reading-note">{t("Recorded grocery prices need exact identities, dates and clear coverage. Evaluation results need support and outcome dates, too.", "Perbandingan memerlukan padanan barang yang tepat, tarikh rekod dan liputan yang jelas. Penilaian juga memerlukan bilangan sampel dan tarikh hasil.")}</p>
    <dl class="comparison-definitions"><div><dt>{t("Exact item and quoted unit", "Padanan barang dan unit harga")}</dt><dd>{t("Item code, source description and quoted unit stay together. Different brands, grades or pack sizes are not silently substituted. Quantities count those quoted units.", "Kod barang, keterangan sumber dan unit harga dikekalkan bersama. Jenama, gred dan saiz pek mesti sepadan. Kuantiti dikira mengikut unit tersebut.")}</dd></div><div><dt>{t("Fresh, dated prices", "Harga terkini dengan tarikh rekod")}</dt><dd>{t("Only validated observations up to three calendar days old enter a comparison. Missing and invalid prices stay unknown; they never become RM0.", "Perbandingan hanya menggunakan rekod sah dalam tempoh tiga hari kalendar. Harga yang tiada atau tidak sah dianggap tidak diketahui.")}</dd></div><div><dt>{t("Complete and partial baskets", "Bakul lengkap dan separa")}</dt><dd>{t("Only stores with every requested item enter the complete-total ranking. Partial stores show coverage and a labelled subtotal, with missing items still unknown.", "Hanya kedai dengan harga bagi semua barang dimasukkan dalam kedudukan jumlah lengkap. Kedai dengan liputan separa menunjukkan subjumlah dan barang tanpa harga.")}</dd></div><div><dt>{t("Item-by-item minimum", "Harga minimum setiap barang")}</dt><dd>{t("The theoretical minimum may combine stores. It excludes travel, delivery costs, unrecorded promotions and stock availability, and is not an optimal shopping route.", "Anggaran minimum boleh menggabungkan beberapa kedai. Anggaran ini tidak mengambil kira perjalanan, penghantaran, promosi tanpa rekod atau stok.")}</dd></div><div><dt>{t("Observed and fixed-store medians", "Median rekod dan median kedai tetap")}</dt><dd>{t("Observed history summarises whichever eligible stores were recorded that day. Forecast evaluation uses a fixed set of stores so changing store coverage does not silently change its target.", "Sejarah harga merumuskan rekod kedai yang layak pada hari tersebut. Penilaian ramalan menggunakan kumpulan kedai tetap supaya sasaran penilaian kekal sama.")}</dd></div></dl>
    <details class="methodology-disclosure"><summary>{t("Nearby distances and reference images", "Jarak kedai berdekatan dan foto rujukan")}</summary><p>{t("Nearby filters use straight-line distance within the selected area. Some store locations are estimated from addresses. Directions are available for verified locations in the current comparison.", "Penapis berdekatan menggunakan jarak garis lurus dalam kawasan pilihan. Sesetengah lokasi kedai dianggarkan berdasarkan alamat. Panduan arah tersedia untuk lokasi yang disahkan dalam perbandingan semasa.")}</p><p>{t("Illustrative item photos do not verify origin, variety, grade, size or pack count. Store logos identify reviewed source branches and imply no affiliation or endorsement. Photo and artwork credits are disclosed beside their use.", "Foto ilustrasi tidak mengesahkan asal, varieti, gred, saiz atau bilangan dalam pek. Logo hanya mengenal pasti cawangan yang disemak. Kredit foto dan karya grafik dipaparkan bersama bahan tersebut.")}</p></details>
  </section>

  <section id="model-performance" class="methodology-section" aria-labelledby="performance-heading" aria-busy={loading} tabindex="-1"><h2 id="performance-heading">{t("Dated model evaluation", "Penilaian model mengikut tarikh")}</h2><p>{t("These are aggregate evaluation errors, not predicted grocery prices. The report covers all evaluated items and districts, independently of the coverage selection above.", "Laporan ini meringkaskan ralat penilaian. Semua barang dan daerah yang dinilai disertakan tanpa mengira pilihan liputan di atas.")}</p>
    {#if loading}<p role="status" class="methodology-loading">{t("Loading evaluation context…", "Memuatkan maklumat penilaian…")}</p>
    {:else if data.problems.performance}<div class="methodology-notice" role="status"><h3>{t("Evaluation results are temporarily unavailable", "Keputusan penilaian tidak tersedia buat sementara")}</h3><p>{message(data.problems.performance)}</p><form method="GET" action="/about-data#model-performance" data-sveltekit-reload>{#each retryFields as [name, value] (name)}<input type="hidden" {name} {value} />{/each}<button type="submit" class="button secondary">{t("Retry evaluation results", "Cuba muatkan semula keputusan")}</button></form></div>
    {:else if data.performance?.status === 'unavailable'}<div class="methodology-notice" role="status"><h3>{t("No evaluation report published", "Laporan penilaian belum diterbitkan")}</h3><p>{t("A prepared public snapshot is not available yet. This does not mean zero model error or approval for public forecasts.", "Ringkasan awam belum tersedia. Ralat model belum dapat ditentukan daripada laporan ini dan ramalan awam belum diluluskan.")}</p></div>
    {:else if report}
      <div class="performance-recommendation"><h3>{t("Persistence remains recommended", "Kaedah harga terakhir masih disyorkan")}</h3><p>{t("Public price forecasts are not approved. A lower MAE can coexist with a higher MASE; support, both metrics and the promotion requirements matter.", "Ramalan harga awam belum diluluskan. MAE yang lebih rendah boleh disertai MASE yang lebih tinggi. Saiz sampel, kedua-dua metrik dan syarat kelulusan perlu dinilai.")}</p></div>
      <dl class="methodology-facts"><div><dt>{t('Evaluation scored', 'Tarikh penilaian')}</dt><dd>{time(report.scored_at)}</dd></div><div><dt>{t('Outcome observations through', 'Rekod hasil sehingga')}</dt><dd>{date(report.observation_cutoff, true)}</dd></div><div><dt>{t('Completed calendar through', 'Tempoh kalendar lengkap sehingga')}</dt><dd>{date(report.calendar_completed_through, true)}</dd></div><div><dt>{t('Target window', 'Tempoh sasaran')}</dt><dd>{date(report.target_start, true)} {t('to', 'hingga')} {date(report.target_end, true)}</dd></div></dl>
      <p class="performance-state">{report.performance_state === 'awaiting_completed_targets' ? t("Awaiting completed targets", "Menunggu tempoh sasaran tamat") : report.performance_state === 'collecting' ? t("Outcome collection in progress", "Rekod hasil sedang dikumpulkan") : t("Target window elapsed; reported gaps remain visible", "Tempoh sasaran tamat. Tarikh tanpa rekod masih dipaparkan")}.</p>
      <p class="methodology-warning">{t(`Limited support: ${report.overall.common_scored} common scored targets out of ${report.overall.planned} archived tasks per method in this report. ${report.overall.pending_targets} outcomes for these tasks have not elapsed; ${report.overall.missing_elapsed_targets} elapsed tasks have no observed outcome. Early results do not establish reliable future performance.`, `Sampel terhad. ${report.overall.common_scored} sasaran dinilai bagi kedua-dua kaedah daripada ${report.overall.planned} tugasan yang diarkibkan bagi setiap kaedah. ${report.overall.pending_targets} sasaran belum sampai tarikh akhir dan ${report.overall.missing_elapsed_targets} sasaran yang telah tamat tiada rekod hasil. Keputusan awal belum mencukupi untuk menilai prestasi akan datang.`)}</p>
      {#if report.calendar_completed_through < report.target_end}<p>{t("Further issuance and outcome collection continue within the target window. This snapshot does not represent full-campaign coverage.", "Ramalan untuk penilaian dan rekod hasil terus dikumpulkan dalam tempoh sasaran. Ringkasan ini meliputi sebahagian daripada kempen.")}</p>{:else}<p>{t("The target calendar has elapsed. Outcome observations may still lag, and this archived-task snapshot does not establish complete campaign coverage.", "Tempoh sasaran telah tamat. Rekod hasil mungkin masih lewat dan ringkasan ini hanya meliputi tugasan yang diarkibkan.")}</p>{/if}
      <h3 class="methodology-subheading">{t("Equal-group comparison", "Perbandingan dengan wajaran kumpulan sama")}</h3><PerformanceMetrics summary={report.overall} />
      <p class="performance-support">{t("Overall MAE averages different native quoted units. Use the exact-item breakdown to judge practical error for a particular item and unit.", "MAE keseluruhan mencampurkan purata bagi unit harga yang berbeza. Rujuk pecahan mengikut barang untuk menilai ralat bagi unit tertentu.")}</p>
      <details class="methodology-disclosure"><summary>{t("How to read MAE, MASE and support", "Cara membaca MAE, MASE dan saiz sampel")}</summary><p>{t("MAE is absolute error in RM per native quoted unit. It is not percentage accuracy or savings. MASE is unitless error scaled by historical variation; lower is better for both metrics.", "MAE ialah purata ralat mutlak dalam RM bagi setiap unit harga. MASE ialah ralat tanpa unit yang diselaraskan mengikut variasi sejarah. Nilai lebih rendah lebih baik bagi kedua-dua metrik.")}</p><p>{t("Each supported exact item, district and native horizon group has equal weight in the macro average. Raw prediction-row volume does not determine its weight. Metrics use outcomes available to both methods; unsupported metrics remain unknown.", "Setiap kumpulan barang, daerah dan ufuk model dengan sampel yang mencukupi mempunyai wajaran sama dalam purata makro. Metrik menggunakan hasil yang tersedia bagi kedua-dua kaedah. Metrik tanpa sokongan dianggap tidak diketahui.")}</p><p>{t('The evaluation covers forecasts issued 1–6 days ahead, corresponding to model horizons 2–7. The required relative reduction in MAE is', 'Penilaian meliputi ramalan 1–6 hari ke hadapan, bersamaan ufuk model 2–7. Pengurangan relatif MAE yang diperlukan ialah')} {(Number(report.minimum_relative_mae_improvement) * 100).toFixed(0)}%. {t('Promotion also requires meeting the other evaluation criteria.', 'Model juga mesti memenuhi kriteria penilaian lain sebelum digunakan.')}</p></details>
      <details class="methodology-disclosure performance-breakdown"><summary>{t("Breakdown by exact item", "Pecahan mengikut barang")} <span>{report.by_item.length}</span></summary><ul>{#each report.by_item as row (row.item_code)}<li><h3>{name(row)}</h3><p>{t("Code", "Kod")} {row.item_code} · {t("Quoted unit", "Unit harga")}: {row.unit}</p><PerformanceMetrics summary={row} /></li>{/each}</ul></details>
      <details class="methodology-disclosure performance-breakdown"><summary>{t("Breakdown by district", "Pecahan mengikut daerah")} <span>{report.by_district.length}</span></summary><ul>{#each report.by_district as row (row.district_id)}<li><h3>{row.district}, {row.state}</h3><PerformanceMetrics summary={row} /></li>{/each}</ul></details>
      <details class="methodology-disclosure performance-breakdown"><summary>{t("Breakdown by days ahead", "Pecahan mengikut hari ke hadapan")} <span>{report.by_horizon.length}</span></summary><ul>{#each report.by_horizon as row (row.model_horizon)}<li><h3>{row.days_ahead_at_issuance} {t(row.days_ahead_at_issuance === 1 ? 'day ahead at issuance' : 'days ahead at issuance', 'ke hadapan ketika diterbitkan')}</h3><p>{t("Native model horizon", "Ufuk asal model")} {row.model_horizon}</p><PerformanceMetrics summary={row} /></li>{/each}</ul></details>
      <details class="methodology-disclosure"><summary>{t("Snapshot identity, issuance and support counts", "Pengenalan laporan, ramalan dan saiz sampel")}</summary><dl class="methodology-facts"><div><dt>{t("Issued targets", "Sasaran diterbitkan")}</dt><dd>{report.overall.issued}</dd></div><div><dt>{t("LightGBM predictions", "Ramalan LightGBM")}</dt><dd>{report.overall.lightgbm_predicted}</dd></div><div><dt>{t("Persistence predictions", "Ramalan kaedah harga terakhir")}</dt><dd>{report.overall.persistence_predicted}</dd></div><div><dt>{t("Observed elapsed outcomes", "Hasil direkod selepas tarikh sasaran")}</dt><dd>{report.overall.observed_elapsed}</dd></div></dl><p>{t('Missing issuance days', 'Hari ramalan tiada')}: {report.missing_issuance_days.length ? report.missing_issuance_days.map(day => date(day, true)).join(', ') : t("None reported", "Tiada dilaporkan")}. {t('Pending issuance days', 'Hari ramalan belum selesai')}: {report.pending_issuance_days.length ? report.pending_issuance_days.map(day => date(day, true)).join(', ') : t("None reported", "Tiada dilaporkan")}.</p><p class="methodology-id">{t("Report", "Laporan")} {report.report_id}</p><p class="methodology-id">{t("Score", "Skor")} {report.score_id}</p><p class="methodology-id">{t("Campaign", "Kempen")} {report.campaign_id}</p><p class="methodology-id">{t("Model run", "Jalankan model")} {report.model_run_id}</p><p>{t("Prepared aggregate snapshot only. The report does not expose individual price predictions or store membership.", "Ringkasan terkumpul sahaja. Laporan ini tidak memaparkan ramalan individu atau senarai kedai dalam model.")}</p></details>
    {/if}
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
    grid-template-columns: minmax(0, 1fr) max-content minmax(0, 1fr);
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

  #source-heading, #comparison-heading, #model-performance {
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
    border-radius: 0;
  }

  .methodology-notice {
    border-radius: 0;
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
