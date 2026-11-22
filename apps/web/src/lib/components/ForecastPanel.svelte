<script lang="ts">
  import type { Forecast } from '#lib/contracts.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, name, date, message } = useLanguage();
  let { forecast, problem, loading = false, retryUrl }: {
    forecast: Forecast | null; problem: string | null; loading?: boolean; retryUrl: string;
  } = $props();
</script>

<section id="price-forecast" class="content-section forecast-section" aria-labelledby="forecast-heading" aria-busy={loading}>
  <h2 id="forecast-heading">{t("Price forecast", "Ramalan harga")}</h2>
  {#if loading}
    <p class="forecast-loading" role="status">{t("Updating forecast status for your comparison…", "Mengemas kini status ramalan bagi perbandingan anda…")}</p>
  {:else if problem || !forecast}
    <div class="forecast-status forecast-error" role="status"><h3>{t('Forecast status unavailable', 'Status ramalan tidak tersedia')}</h3><p>{message(problem) ?? t('The forecast status could not be verified. Recorded prices and history remain separate.', 'Status ramalan tidak dapat disahkan. Rekod dan sejarah harga disediakan secara berasingan.')}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>{t('Retry forecast status', 'Semak semula status ramalan')}</a></div>
  {:else}
    <p class="forecast-context"><strong>{name(forecast.item)}</strong><span>{t('Code', 'Kod')} {forecast.item.item_code} · {t('Quoted unit', 'Unit harga')}: {forecast.item.unit}</span><span>{forecast.district.district}, {date(forecast.as_of, true)}</span></p>
    <div class="forecast-status" role="status">
      {#if forecast.reason === 'evaluation_in_progress'}<h3>{t("Forecast evaluation in progress", "Penilaian ramalan sedang dijalankan")}</h3><p>{t("Predictions are checked against subsequently recorded prices before publication. No approved price predictions or uncertainty intervals are available yet.", "Ramalan disemak dengan harga yang direkod kemudian sebelum diterbitkan. Ramalan harga dan julat ketidakpastian yang diluluskan belum tersedia.")}</p>
      {:else if forecast.reason === 'historical_comparison'}<h3>{t("Forecast unavailable for this date", "Ramalan tidak tersedia bagi tarikh ini")}</h3><p>{t("Forecasts are not reconstructed for historical comparisons. Recorded prices and history describe your selected date.", "Ramalan tidak dibina semula untuk tarikh lampau. Rekod dan sejarah harga mengikut tarikh pilihan anda.")}</p>
      {:else}<h3>{t("Forecast unavailable for this release", "Ramalan tidak tersedia bagi keluaran ini")}</h3><p>{t("This retained data release does not provide current predictions. Recorded prices and history remain tied to this release.", "Keluaran data yang disimpan ini tidak mengandungi ramalan terkini. Rekod dan sejarah harga merujuk kepada keluaran ini.")}</p>{/if}
    </div>
  {/if}
  {#if !loading}<details class="forecast-methodology"><summary>{t("How forecast evaluation works", "Cara ramalan dinilai")}</summary><div><p>{t("A future published forecast would describe the district median for a fixed set of stores, rather than an individual store quote.", "Ramalan yang diterbitkan kelak akan menganggarkan median daerah bagi kumpulan kedai tetap.")}</p><p>{t("The evaluation currently checks horizons of 1–6 days ahead. This does not indicate an approved forecast.", "Penilaian meliputi tempoh 1 hingga 6 hari akan datang. Ramalan belum diluluskan.")}</p><p>{t("Uncertainty intervals will be published only when their calibration is supported by evaluation.", "Julat ketidakpastian hanya akan diterbitkan apabila penilaian menyokong kalibrasinya.")}</p></div></details>{/if}
</section>
