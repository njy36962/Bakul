<script lang="ts">
  import type {PerformanceAggregate} from '#lib/performance-contract.ts';
  import {languageTag, useLanguage} from '#lib/language.ts';
  const {current, t} = useLanguage();
  let {summary}: {summary: PerformanceAggregate} = $props();
  function value(metric: string | null): string { return metric === null ? t("Not supported", "Sampel tidak mencukupi") : new Intl.NumberFormat(languageTag(current()), {maximumFractionDigits: 4}).format(Number(metric)); }
</script>

<div class="performance-methods">
  <div><h4>{t("LightGBM candidate", "Calon LightGBM")}</h4><dl><div><dt>Macro MAE</dt><dd>{summary.lightgbm_macro_mae === null ? t("Not supported", "Sampel tidak mencukupi") : `RM ${value(summary.lightgbm_macro_mae)}`}<span>{t("per quoted unit", "bagi setiap unit harga")}</span></dd></div><div><dt>Macro MASE</dt><dd>{value(summary.lightgbm_macro_mase)}<span>{t("scaled error; unitless", "ralat terskala tanpa unit")}</span></dd></div></dl></div>
  <div><h4>{t("Persistence baseline", "Asas kaedah harga terakhir")}</h4><dl><div><dt>Macro MAE</dt><dd>{summary.persistence_macro_mae === null ? t("Not supported", "Sampel tidak mencukupi") : `RM ${value(summary.persistence_macro_mae)}`}<span>{t("per quoted unit", "bagi setiap unit harga")}</span></dd></div><div><dt>Macro MASE</dt><dd>{value(summary.persistence_macro_mase)}<span>{t("scaled error; unitless", "ralat terskala tanpa unit")}</span></dd></div></dl></div>
</div>
<p class="performance-support">{t(`${summary.common_scored} common scored ${summary.common_scored === 1 ? 'target' : 'targets'} across ${summary.supported_groups} supported ${summary.supported_groups === 1 ? 'group' : 'groups'}. MASE uses ${summary.mase_common_n} ${summary.mase_common_n === 1 ? 'target' : 'targets'} across ${summary.mase_supported_groups} ${summary.mase_supported_groups === 1 ? 'group' : 'groups'}.`, `${summary.common_scored} sasaran bersama dinilai dalam ${summary.supported_groups} kumpulan. MASE menggunakan ${summary.mase_common_n} sasaran dalam ${summary.mase_supported_groups} kumpulan.`)}</p>
<p class="performance-relative">{#if summary.relative_mae_improvement_pct === null}{t('Relative MAE improvement is not defined when the baseline error is zero or unsupported.', 'Perubahan relatif MAE tidak dapat dikira apabila ralat asas sifar atau sampelnya tidak mencukupi.')}{:else}{Math.abs(Number(summary.relative_mae_improvement_pct)).toFixed(2)}% {t(`${Number(summary.relative_mae_improvement_pct) >= 0 ? 'lower' : 'higher'} MAE than persistence. This measures error change, not price savings or percentage accuracy.`, `MAE ${Number(summary.relative_mae_improvement_pct) >= 0 ? 'lebih rendah' : 'lebih tinggi'} berbanding kaedah harga terakhir. Ini mengukur perubahan ralat.`)}{/if}</p>
