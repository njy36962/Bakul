<script lang="ts">
  import type { Forecast } from '#lib/contracts.ts';
  import { formatDate } from '#lib/format.ts';
  let { forecast, problem, loading = false, retryUrl }: {
    forecast: Forecast | null; problem: string | null; loading?: boolean; retryUrl: string;
  } = $props();
</script>

<section id="price-forecast" class="content-section forecast-section" aria-labelledby="forecast-heading" aria-busy={loading}>
  <h2 id="forecast-heading">Price forecast</h2>
  {#if loading}
    <p class="forecast-loading" role="status">Updating forecast status for your comparison…</p>
  {:else if problem || !forecast}
    <div class="forecast-status forecast-error" role="status"><h3>Forecast status unavailable</h3><p>{problem ?? 'The forecast status could not be verified. Recorded prices and history remain separate.'}</p><a class="button secondary" href={retryUrl} data-sveltekit-reload>Retry forecast status</a></div>
  {:else}
    <p class="forecast-context"><strong>{forecast.item.item}</strong><span>Code {forecast.item.item_code} · Quoted unit: {forecast.item.unit}</span><span>{forecast.district.district}, {formatDate(forecast.as_of, true)}</span></p>
    <div class="forecast-status" role="status">
      {#if forecast.reason === 'evaluation_in_progress'}<h3>Forecast evaluation in progress</h3><p>Predictions are checked against subsequently recorded prices before publication. No approved price predictions or uncertainty intervals are available yet.</p>
      {:else if forecast.reason === 'historical_comparison'}<h3>Forecast unavailable for this date</h3><p>Forecasts are not reconstructed for historical comparisons. Recorded prices and history describe your selected date.</p>
      {:else}<h3>Forecast unavailable for this release</h3><p>This retained data release does not provide current predictions. Recorded prices and history remain tied to this release.</p>{/if}
    </div>
  {/if}
  {#if !loading}<details class="forecast-methodology"><summary>How forecast evaluation works</summary><div><p>A future published forecast would describe the district median for a fixed set of stores, rather than an individual store quote.</p><p>The evaluation currently checks horizons of 1–6 days ahead. This does not indicate an approved forecast.</p><p>Uncertainty intervals will be published only when their calibration is supported by evaluation.</p></div></details>{/if}
</section>
