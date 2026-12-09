<script lang="ts">
  import type { ECharts, EChartsCoreOption } from 'echarts/core';
  import { isStateArea, type History, type HistoryPoint } from '#lib/contracts.ts';
  import { formatMoney } from '#lib/format.ts';
  import { useLanguage } from '#lib/language.ts';
  const { t, date } = useLanguage();

  let { history }: { history: History } = $props();
  let chartFailed = $state(false);
  const medianLabel = $derived(isStateArea(history.district.district_id)
    ? t('Observed state median', 'Median harga negeri')
    : t('Observed district median', 'Median harga daerah'));

  function options(points: HistoryPoint[], style: CSSStyleDeclaration): EChartsCoreOption {
    const token = (name: string) => style.getPropertyValue(name).trim();
    const paper = token('--paper');
    const label = token('--chart-label');
    const axis = token('--chart-axis');
    const observed = token('--chart-observed');

    return {
      animation: false,
      textStyle: { fontFamily: style.fontFamily },
      aria: { enabled: true, description: t(`${medianLabel}. ${history.observed_days} days recorded and ${history.missing_days} days missing.`, `${medianLabel}. ${history.observed_days} hari dengan rekod dan ${history.missing_days} hari tanpa rekod.`) },
      grid: { left: 56, right: 18, top: 22, bottom: 44 },
      tooltip: {
        trigger: 'axis', renderMode: 'richText', backgroundColor: paper,
        borderColor: axis, textStyle: { color: token('--ink'), fontSize: 13 },
        axisPointer: { lineStyle: { color: axis } },
        formatter: (params: unknown) => {
          const first = Array.isArray(params) ? params[0] : null;
          const index = first && typeof first.dataIndex === 'number' ? first.dataIndex : -1;
          const point = points[index];
          if (!point) return '';
          return `${date(point.date, true)}\n${point.median_price === null ? t('No observation', 'Tiada rekod') : formatMoney(point.median_price, true)}\n${point.premise_count} ${t('contributing stores', 'kedai dengan rekod')}`;
        },
      },
      xAxis: {
        type: 'category', boundaryGap: false, data: points.map((point) => point.date),
        axisLine: { lineStyle: { color: axis } }, axisTick: { show: false },
        axisLabel: { color: label, fontSize: 12, margin: 14,
          formatter: (value: string) => date(value), hideOverlap: true },
      },
      yAxis: {
        type: 'value', scale: true, minInterval: 0.01,
        axisLabel: { color: label, fontSize: 12,
          formatter: (value: number) => `RM${value.toFixed(2)}` },
        splitLine: { lineStyle: { color: token('--chart-grid'), type: 'dashed' } },
      },
      series: [{
        name: medianLabel, type: 'line',
        data: points.map((point) => point.median_price === null ? null : Number(point.median_price)),
        connectNulls: false, smooth: false, symbol: 'circle', symbolSize: 6,
        lineStyle: { width: 3, color: observed },
        itemStyle: { color: observed, borderColor: paper, borderWidth: 2 },
        emphasis: { scale: 1.6 },
      }],
    };
  }

  function drawChart(container: HTMLDivElement) {
    const chartOptions = options(history.points, getComputedStyle(container));
    let disposed = false;
    let chart: ECharts | undefined;
    let resize: ResizeObserver | undefined;
    void import('#lib/price-chart.ts').then(({ createPriceChart }) => {
        if (disposed) return;
        chart = createPriceChart(container, chartOptions);
        resize = new ResizeObserver(() => chart?.resize());
        resize.observe(container);
      }).catch(() => { if (!disposed) chartFailed = true; });
    return () => { disposed = true; resize?.disconnect(); chart?.dispose(); };
  }
</script>

<div class="history-content">
  <div class="chart-context">
    <span class="chart-key"><span></span>{medianLabel}</span>
    <span>{t(`${history.observed_days} of ${history.points.length} days recorded`, `${history.observed_days} daripada ${history.points.length} hari direkod`)}</span>
  </div>
  {#if history.observed_days === 0}
    <div class="empty-state history-empty">
      <h3>{t("No recorded prices for these dates", "Tiada rekod harga bagi tarikh ini")}</h3>
      <p>{t("Try another date or area. Missing observations are unknown.", "Cuba tarikh atau kawasan lain. Harga tanpa rekod tidak diketahui.")}</p>
    </div>
  {:else if chartFailed}
    <div class="empty-state history-empty">
      <h3>{t("The chart could not be displayed", "Carta tidak dapat dipaparkan")}</h3>
      <p>{t("All recorded values are available in the daily records below.", "Semua harga yang direkod tersedia dalam jadual harian di bawah.")}</p>
    </div>
  {:else}
    <div {@attach drawChart} class="price-chart" role="img"
      aria-label={t(`Observed median prices from ${date(history.start)} to ${date(history.end)}. ${history.missing_days} missing days appear as gaps. The daily records table has every value.`, `Median harga dari ${date(history.start)} hingga ${date(history.end)}. Terdapat ${history.missing_days} hari tanpa rekod. Semua nilai tersedia dalam jadual harian.`)}></div>
  {/if}
  <p class="chart-note">{t(`A daily median of recorded stores, in ${history.item.unit}. Gaps mean no observation; store coverage can change.`, `Median harian harga kedai bagi ${history.item.unit}. Ruang kosong menandakan tiada rekod. Liputan kedai boleh berubah.`)}</p>
  <details class="daily-records">
    <summary>{t('View daily records', 'Lihat rekod harian')} <span>{history.points.length} {t('days', 'hari')}</span></summary>
    <div class="table-wrap">
      <table>
        <caption class="sr-only">{t("Daily observed medians and contributing stores, including missing dates", "Median harga harian dan bilangan kedai, termasuk tarikh tanpa rekod")}</caption>
        <thead><tr><th scope="col">{t("Date", "Tarikh")}</th><th scope="col">{t("Median price", "Harga median")}</th><th scope="col">{t("Stores recorded", "Kedai dengan rekod")}</th></tr></thead>
        <tbody>
          {#each history.points as point (point.date)}
            <tr><th scope="row">{date(point.date, true)}</th>
              <td>{point.median_price === null ? t('No observation', 'Tiada rekod') : formatMoney(point.median_price, true)}</td>
              <td>{point.premise_count}</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
  </details>
</div>
