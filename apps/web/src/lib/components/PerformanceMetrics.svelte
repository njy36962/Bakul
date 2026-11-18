<script lang="ts">
  import type {PerformanceAggregate} from '#lib/performance-contract.ts';
  let {summary}: {summary: PerformanceAggregate} = $props();
  function value(metric: string | null): string { return metric === null ? 'Not supported' : new Intl.NumberFormat('en-MY', {maximumFractionDigits: 4}).format(Number(metric)); }
</script>

<div class="performance-methods">
  <div><h4>LightGBM candidate</h4><dl><div><dt>Macro MAE</dt><dd>{summary.lightgbm_macro_mae === null ? 'Not supported' : `RM ${value(summary.lightgbm_macro_mae)}`}<span>per quoted unit</span></dd></div><div><dt>Macro MASE</dt><dd>{value(summary.lightgbm_macro_mase)}<span>scaled error; unitless</span></dd></div></dl></div>
  <div><h4>Persistence baseline</h4><dl><div><dt>Macro MAE</dt><dd>{summary.persistence_macro_mae === null ? 'Not supported' : `RM ${value(summary.persistence_macro_mae)}`}<span>per quoted unit</span></dd></div><div><dt>Macro MASE</dt><dd>{value(summary.persistence_macro_mase)}<span>scaled error; unitless</span></dd></div></dl></div>
</div>
<p class="performance-support">{summary.common_scored} common scored {summary.common_scored === 1 ? 'target' : 'targets'} across {summary.supported_groups} supported {summary.supported_groups === 1 ? 'group' : 'groups'}. MASE uses {summary.mase_common_n} {summary.mase_common_n === 1 ? 'target' : 'targets'} across {summary.mase_supported_groups} {summary.mase_supported_groups === 1 ? 'group' : 'groups'}.</p>
<p class="performance-relative">{#if summary.relative_mae_improvement_pct === null}Relative MAE improvement is not defined when the baseline error is zero or unsupported.{:else}{Math.abs(Number(summary.relative_mae_improvement_pct)).toFixed(2)}% {Number(summary.relative_mae_improvement_pct) >= 0 ? 'lower' : 'higher'} MAE than persistence. This measures error change, not price savings or percentage accuracy.{/if}</p>
