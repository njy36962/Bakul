import {z} from 'zod';
import {isoDate} from '#lib/contracts.ts';
import {addDays} from '#lib/format.ts';

const count = z.number().int().nonnegative().max(Number.MAX_SAFE_INTEGER);
const metric = z.string().max(100).regex(/^\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/).refine(value => Number.isFinite(Number(value)) && Number(value) >= 0);
const signedMetric = z.string().max(100).regex(/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/).refine(value => Number.isFinite(Number(value)));
const identity = z.string().regex(/^[a-f0-9]{64}$/);
export const supportFields = {
  planned: count, elapsed: count, pending_targets: count, issued: count, lightgbm_predicted: count,
  persistence_predicted: count, observed_elapsed: count, missing_elapsed_targets: count, common_scored: count,
};
const aggregateFields = {...supportFields, supported_groups: count, mase_supported_groups: count, mase_common_n: count,
  lightgbm_macro_mae: metric.nullable(), persistence_macro_mae: metric.nullable(), lightgbm_macro_mase: metric.nullable(),
  persistence_macro_mase: metric.nullable(), relative_mae_improvement_pct: signedMetric.nullable()};
const aggregateBase = z.object(aggregateFields).strict();
function aggregateValid(value: z.infer<typeof aggregateBase>): boolean {
  return value.planned === value.elapsed + value.pending_targets && value.elapsed === value.observed_elapsed + value.missing_elapsed_targets &&
    value.issued <= value.planned && Math.max(value.lightgbm_predicted, value.persistence_predicted) <= value.issued &&
    value.common_scored <= Math.min(value.observed_elapsed, value.lightgbm_predicted, value.persistence_predicted) &&
    value.mase_common_n <= value.common_scored && value.supported_groups <= value.common_scored &&
    value.mase_supported_groups <= Math.min(value.supported_groups, value.mase_common_n) &&
    (value.supported_groups > 0) === (value.common_scored > 0) &&
    (value.mase_supported_groups > 0) === (value.mase_common_n > 0) &&
    (value.lightgbm_macro_mae !== null) === (value.supported_groups > 0) &&
    (value.persistence_macro_mae !== null) === (value.supported_groups > 0) &&
    (value.lightgbm_macro_mase !== null) === (value.mase_supported_groups > 0) &&
    (value.persistence_macro_mase !== null) === (value.mase_supported_groups > 0) &&
    (value.relative_mae_improvement_pct !== null) === (value.persistence_macro_mae !== null && Number(value.persistence_macro_mae) > 0);
}
export const performanceAggregateSchema = aggregateBase.refine(aggregateValid, 'Inconsistent evaluation support or unsupported metrics');
export type PerformanceAggregate = z.infer<typeof performanceAggregateSchema>;
const itemAggregate = z.object({...aggregateFields, item_code: z.number().int().positive(), item: z.string().min(1).max(500), unit: z.string().min(1).max(100)}).strict().refine(aggregateValid);
const districtAggregate = z.object({...aggregateFields, district_id: z.string().regex(/^[a-zA-Z0-9-]{1,80}$/), state: z.string().min(1).max(100), district: z.string().min(1).max(100)}).strict().refine(aggregateValid);
const horizonAggregate = z.object({...aggregateFields, model_horizon: z.number().int().min(2).max(7), days_ahead_at_issuance: z.number().int().min(1).max(6)}).strict()
  .refine(value => aggregateValid(value) && value.days_ahead_at_issuance === value.model_horizon - 1);
const reportSchema = z.object({
  score_id: identity, campaign_id: identity, model_run_id: identity, report_id: identity,
  scored_at: z.iso.datetime({offset: true}).refine(value => Date.parse(value) <= Date.now()),
  observation_cutoff: isoDate, calendar_completed_through: isoDate, target_start: isoDate, target_end: isoDate,
  performance_state: z.enum(['awaiting_completed_targets', 'collecting', 'window_elapsed_with_reported_gaps']), final_window_elapsed: z.boolean(),
  forecast_enabled: z.literal(false), recommended_method: z.literal('persistence'), promotion_status: z.literal('not_approved'),
  minimum_relative_mae_improvement: metric.refine(value => Number(value) <= 1), series_kind: z.literal('fixed_store_panel_median'),
  aggregation: z.literal('macro_item_district_horizon_common'), missing_issuance_days: z.array(isoDate).max(100), pending_issuance_days: z.array(isoDate).max(100),
  scope: z.object({item_code: z.number().int().positive().nullable(), district_id: z.string().min(1).max(80).nullable()}).strict(),
  overall: performanceAggregateSchema, by_item: z.array(itemAggregate).min(1).max(1200),
  by_district: z.array(districtAggregate).min(1).max(1200), by_horizon: z.array(horizonAggregate).min(1).max(6),
}).strict().superRefine((value, ctx) => {
  if (Number.isNaN(Date.parse(value.scored_at))) {ctx.addIssue({code: 'custom', message: 'Invalid scoring timestamp'}); return;}
  const scoringDay = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kuala_Lumpur', year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date(value.scored_at));
  if (value.target_end < value.target_start || value.observation_cutoff > value.calendar_completed_through ||
    value.final_window_elapsed !== (value.observation_cutoff >= value.target_end) || value.calendar_completed_through !== addDays(scoringDay, -1))
    ctx.addIssue({code: 'custom', message: 'Inconsistent evaluation chronology'});
  const sums = [...Object.keys(supportFields), 'supported_groups', 'mase_supported_groups', 'mase_common_n'] as (keyof typeof supportFields | 'supported_groups' | 'mase_supported_groups' | 'mase_common_n')[];
  for (const rows of [value.by_item, value.by_district, value.by_horizon]) for (const key of sums)
    if (rows.reduce((sum, row) => sum + row[key], 0) !== value.overall[key]) ctx.addIssue({code: 'custom', message: 'Breakdown support does not match overall support'});
  if (new Set(value.by_item.map(row => row.item_code)).size !== value.by_item.length ||
      new Set(value.by_district.map(row => row.district_id)).size !== value.by_district.length ||
      new Set(value.by_horizon.map(row => row.model_horizon)).size !== value.by_horizon.length ||
      value.scope.item_code !== null && (value.by_item.length !== 1 || value.by_item[0].item_code !== value.scope.item_code) ||
      value.scope.district_id !== null && (value.by_district.length !== 1 || value.by_district[0].district_id !== value.scope.district_id))
    ctx.addIssue({code: 'custom', message: 'Conflicting evaluation scope or identities'});
});
export const modelPerformanceSchema = z.object({as_of: isoDate, status: z.enum(['available', 'unavailable']), reason: z.literal('not_published').nullable(),
  forecast_enabled: z.literal(false), report: reportSchema.nullable()}).strict().superRefine((value, ctx) => {
  if (value.status === 'available' ? !value.report || value.reason !== null : value.report !== null || value.reason !== 'not_published')
    ctx.addIssue({code: 'custom', message: 'Invalid performance publication state'});
  if (value.report && (value.report.calendar_completed_through >= value.as_of || value.report.observation_cutoff > value.as_of))
    ctx.addIssue({code: 'custom', message: 'Future evaluation snapshot'});
});
export type ModelPerformance = z.infer<typeof modelPerformanceSchema>;
