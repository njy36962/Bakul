<script lang="ts">
  import type { ECharts, EChartsCoreOption } from 'echarts/core';
  import type { History, HistoryPoint } from '#lib/contracts.ts';
  import { formatDate, formatMoney } from '#lib/format.ts';

  let { history }: { history: History } = $props();
  let chartFailed = $state(false);

  function options(points: HistoryPoint[]): EChartsCoreOption {
    return {
      animation: false,
      textStyle: { fontFamily: 'Albert Sans Variable, sans-serif' },
      aria: { enabled: true, description: `Observed district median prices. ${history.observed_days} days recorded and ${history.missing_days} days missing. Missing dates are not connected.` },
      grid: { left: 56, right: 18, top: 22, bottom: 44 },
      tooltip: {
        trigger: 'axis', renderMode: 'richText', backgroundColor: '#FFFFFF',
        borderColor: '#D8E2ED', textStyle: { color: '#16243A', fontSize: 13 },
        formatter: (params: unknown) => {
          const first = Array.isArray(params) ? params[0] : null;
          const index = first && typeof first.dataIndex === 'number' ? first.dataIndex : -1;
          const point = points[index];
          if (!point) return '';
          return `${formatDate(point.date, true)}\n${point.median_price === null ? 'No observation' : formatMoney(point.median_price, true)}\n${point.premise_count} contributing stores`;
        },
      },
      xAxis: {
        type: 'category', boundaryGap: false, data: points.map((point) => point.date),
        axisLine: { lineStyle: { color: '#D8E2ED' } }, axisTick: { show: false },
        axisLabel: { color: '#5F7086', fontSize: 12, margin: 14,
          formatter: (value: string) => formatDate(value), hideOverlap: true },
      },
      yAxis: {
        type: 'value', scale: true, minInterval: 0.01,
        axisLabel: { color: '#5F7086', fontSize: 12,
          formatter: (value: number) => `RM${value.toFixed(2)}` },
        splitLine: { lineStyle: { color: '#E9EEF5', type: 'dashed' } },
      },
      series: [{
        name: 'Observed district median', type: 'line',
        data: points.map((point) => point.median_price === null ? null : Number(point.median_price)),
        connectNulls: false, smooth: false, symbol: 'circle', symbolSize: 6,
        lineStyle: { width: 3, color: '#16365D' },
        itemStyle: { color: '#16365D', borderColor: '#FFFFFF', borderWidth: 2 },
        emphasis: { scale: 1.6 },
      }],
    };
  }

  function drawChart(container: HTMLDivElement) {
    const chartOptions = options(history.points);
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
    <span class="chart-key"><span></span>Observed district median</span>
    <span>{history.observed_days} of {history.points.length} days recorded</span>
  </div>
  {#if history.observed_days === 0}
    <div class="empty-state history-empty">
      <h3>No recorded prices for these dates</h3>
      <p>Try another date or district. Missing observations are unknown, not RM0.</p>
    </div>
  {:else if chartFailed}
    <div class="empty-state history-empty">
      <h3>The chart could not be displayed</h3>
      <p>All recorded values are available in the daily records below.</p>
    </div>
  {:else}
    <div {@attach drawChart} class="price-chart" role="img"
      aria-label={`Observed median prices from ${formatDate(history.start)} to ${formatDate(history.end)}. ${history.missing_days} missing days appear as gaps. The daily records table has every value.`}></div>
  {/if}
  <p class="chart-note">A daily median of recorded stores, in {history.item.unit}. Gaps mean no observation; store coverage can change.</p>
  <details class="daily-records">
    <summary>View daily records <span>{history.points.length} days</span></summary>
    <div class="table-wrap">
      <table>
        <caption class="sr-only">Daily observed district medians and contributing premises, including missing dates</caption>
        <thead><tr><th scope="col">Date</th><th scope="col">Median price</th><th scope="col">Stores recorded</th></tr></thead>
        <tbody>
          {#each history.points as point (point.date)}
            <tr><th scope="row">{formatDate(point.date, true)}</th>
              <td>{point.median_price === null ? 'No observation' : formatMoney(point.median_price, true)}</td>
              <td>{point.premise_count}</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
  </details>
</div>
