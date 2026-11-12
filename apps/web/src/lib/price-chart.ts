import { init, use, type EChartsCoreOption } from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { AriaComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';

use([LineChart, GridComponent, TooltipComponent, AriaComponent, SVGRenderer]);

export function createPriceChart(container: HTMLDivElement, options: EChartsCoreOption) {
  const chart = init(container, undefined, { renderer: 'svg' });
  chart.setOption(options);
  return chart;
}
