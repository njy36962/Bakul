import {readFileSync} from 'node:fs';
import {expect, it, vi} from 'vitest';
import {modelPerformanceSchema} from '../../src/lib/performance-contract.ts';
import {performanceFixture} from '../fixtures/performance.ts';
import {loadMethodology} from '../../src/lib/server/methodology-data.ts';
import {malaysiaToday} from '../../src/lib/format.ts';

const saved = (name: string) => JSON.parse(readFileSync(new URL(`../fixtures/api/${name}.json`, import.meta.url), 'utf8'));
const status = saved('pilot/data-status');
const catalogue = saved('catalogue/pilot-district-1');
function transport(change?: (body: any, url: URL) => unknown) {
  return vi.fn<typeof fetch>(async input => {
    const url = new URL(String(input));
    const body = url.pathname.endsWith('model-performance') ? performanceFixture() : url.pathname.endsWith('data-status') ? status :
      url.pathname.endsWith('store-locations') ? {release_id: status.release_id, as_of: status.as_of, rules_version: status.rules_version,
        district: catalogue.district, total_stores: 65, verified_count: 0, excluded_count: 65, locations: []} : {...catalogue, as_of: url.searchParams.get('as_of')};
    const value = change ? change(structuredClone(body), url) : body;
    return value instanceof Response ? value : Response.json(value);
  });
}
const load = (fetcher: typeof fetch, query = '') => loadMethodology(fetcher, 'http://private-api.test', new URL(`http://web.test/about-data?${query}`));

it('validates prepared aggregate support, scope, chronology and a closed public forecast gate', () => {
  expect(modelPerformanceSchema.parse(performanceFixture()).report?.overall.common_scored).toBe(2);
  for (const mutate of [
    (value: any) => {value.forecast_enabled = true;},
    (value: any) => {value.report.model_path = '/private/model.bin';},
    (value: any) => {value.report.overall.planned++;},
    (value: any) => {value.report.by_item[0].common_scored++;},
    (value: any) => {value.report.by_item[1].lightgbm_macro_mae = '0';},
    (value: any) => {value.report.by_horizon[0].days_ahead_at_issuance = 2;},
    (value: any) => {value.report.scored_at = '2099-01-01T00:00:00Z';},
    (value: any) => {value.report.calendar_completed_through = value.as_of;},
    (value: any) => {value.report.scope.item_code = 999;},
  ]) {const value = performanceFixture(); mutate(value); expect(modelPerformanceSchema.safeParse(value).success).toBe(false);}
});
it('accepts unpublished and unsupported/zero-baseline results without inventing metric values', () => {
  expect(modelPerformanceSchema.parse({as_of: malaysiaToday(), status: 'unavailable', reason: 'not_published', forecast_enabled: false, report: null}).report).toBeNull();
  const value = performanceFixture(); const report = value.report!;
  for (const row of [report.overall, ...report.by_item, ...report.by_district, ...report.by_horizon]) if (row.persistence_macro_mae !== null) {
    row.persistence_macro_mae = '0'; row.relative_mae_improvement_pct = null;
  }
  expect(modelPerformanceSchema.safeParse(value).success).toBe(true);
});
it('keeps an elapsed calendar distinct from a lagging outcome-observation cutoff', () => {
  const value = performanceFixture(); const report = value.report!;
  report.target_end = report.calendar_completed_through;
  report.observation_cutoff = new Date(Date.parse(report.target_end + 'T00:00:00Z') - 86_400_000).toISOString().slice(0, 10);
  report.target_start = report.observation_cutoff; report.final_window_elapsed = false;
  expect(modelPerformanceSchema.safeParse(value).success).toBe(true);
  report.final_window_elapsed = true;
  expect(modelPerformanceSchema.safeParse(value).success).toBe(false);
});
it('keeps prepared performance usable during a price-database failure, with private errors removed', async () => {
  const data = await load(transport((body, url) => url.pathname.endsWith('model-performance') ? body : new Response('private details', {status: 503})));
  expect(data.performance?.report?.overall.common_scored).toBe(2); expect(data.problems.source).not.toBeNull();
  expect(data.status).toBeNull(); expect(JSON.stringify(data)).not.toContain('private details');
});
it('keeps source coverage when performance is unavailable and pins both coverage calls', async () => {
  const fetcher = transport((body, url) => url.pathname.endsWith('model-performance') ? new Response('', {status: 503}) : body);
  const data = await load(fetcher); expect(data.status).not.toBeNull(); expect(data.catalogue?.total).toBe(25);
  expect(data.problems.performance).not.toBeNull(); expect(data.performance).toBeNull();
  for (const [input] of fetcher.mock.calls) {const url = new URL(String(input)); if (url.pathname.endsWith('items') || url.pathname.endsWith('store-locations')) expect(url.searchParams.get('release_id')).toBe(status.release_id);}
});
it('rejects mixed coverage releases and an unexpectedly filtered evaluation report independently', async () => {
  const data = await load(transport((body, url) => url.pathname.endsWith('items') ? {...body, release_id: '00000000-0000-4000-8000-000000000001'} :
    url.pathname.endsWith('model-performance') ? {...body, report: {...body.report, scope: {item_code: 1, district_id: null}}} : body));
  expect(data.catalogue).toBeNull(); expect(data.performance).toBeNull(); expect(data.status).not.toBeNull();
});
it('keeps the static/evaluation path available for invalid source filters', async () => {
  const data = await load(transport(), 'as_of=2026-02-30'); expect(data.invalidQuery).not.toBeNull();
  expect(data.performance).not.toBeNull(); expect(data.status).toBeNull();
});
