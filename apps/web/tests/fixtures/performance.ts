import type {ModelPerformance, PerformanceAggregate} from '../../src/lib/performance-contract.ts';
import {addDays, malaysiaToday} from '../../src/lib/format.ts';

export function performanceFixture(): ModelPerformance {
  const asOf = malaysiaToday(), cutoff = addDays(asOf, -1);
  const supported: PerformanceAggregate = {planned: 4, elapsed: 2, pending_targets: 2, issued: 4,
    lightgbm_predicted: 4, persistence_predicted: 4, observed_elapsed: 2, missing_elapsed_targets: 0, common_scored: 2,
    supported_groups: 1, mase_supported_groups: 1, mase_common_n: 2, lightgbm_macro_mae: '0.20', persistence_macro_mae: '0.25',
    lightgbm_macro_mase: '1.2', persistence_macro_mase: '1.0', relative_mae_improvement_pct: '20'};
  const unsupported: PerformanceAggregate = {planned: 4, elapsed: 2, pending_targets: 2, issued: 3,
    lightgbm_predicted: 3, persistence_predicted: 3, observed_elapsed: 0, missing_elapsed_targets: 2, common_scored: 0,
    supported_groups: 0, mase_supported_groups: 0, mase_common_n: 0, lightgbm_macro_mae: null, persistence_macro_mae: null,
    lightgbm_macro_mase: null, persistence_macro_mase: null, relative_mae_improvement_pct: null};
  return {as_of: asOf, status: 'available', reason: null, forecast_enabled: false, report: {
    report_id: '1'.repeat(64), score_id: '2'.repeat(64), campaign_id: '3'.repeat(64), model_run_id: '4'.repeat(64),
    scored_at: new Date().toISOString(), observation_cutoff: cutoff, calendar_completed_through: cutoff,
    target_start: cutoff, target_end: addDays(asOf, 10), performance_state: 'collecting', final_window_elapsed: false,
    forecast_enabled: false, recommended_method: 'persistence', promotion_status: 'not_approved', minimum_relative_mae_improvement: '0.05',
    series_kind: 'fixed_store_panel_median', aggregation: 'macro_item_district_horizon_common', missing_issuance_days: [], pending_issuance_days: [],
    scope: {item_code: null, district_id: null}, overall: {...supported, planned: 8, elapsed: 4, pending_targets: 4, issued: 7,
      lightgbm_predicted: 7, persistence_predicted: 7, missing_elapsed_targets: 2},
    by_item: [{...supported, item_code: 1, item: 'AYAM BERSIH - STANDARD', unit: '1kg'},
      {...unsupported, item_code: 47, item: 'IKAN CENCARU (ANTARA 4 HINGGA 6 EKOR SEKILOGRAM)', unit: '1kg'}],
    by_district: [{...supported, district_id: 'pilot-district-1', district: 'Johor Bahru', state: 'Johor'},
      {...unsupported, district_id: 'pilot-district-2', district: 'Kinta', state: 'Perak'}],
    by_horizon: [{...supported, model_horizon: 2, days_ahead_at_issuance: 1}, {...unsupported, model_horizon: 3, days_ahead_at_issuance: 2}],
  }};
}
