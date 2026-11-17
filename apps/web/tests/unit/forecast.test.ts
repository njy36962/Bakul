import {readFileSync} from 'node:fs';
import {describe, expect, it, vi} from 'vitest';
import {districtSchema, forecastSchema} from '../../src/lib/contracts.ts';
import {loadItemScreen} from '../../src/lib/server/item-data.ts';
import {addDays} from '../../src/lib/format.ts';

const fixture = (name: string) => JSON.parse(readFileSync(new URL(`../fixtures/api/pilot/${name}.json`, import.meta.url), 'utf8'));
const status = fixture('data-status');
const prices = fixture('chicken_pilot-district-1_prices');
const retained = '00000000-0000-4000-8000-000000000999';
function unavailable() { return {release_id: status.release_id, as_of: status.as_of, rules_version: status.rules_version,
  item: prices.item, district: prices.district, status: 'unavailable', reason: 'evaluation_in_progress',
  forecast_enabled: false, series_kind: 'fixed_store_panel_median', forecast: null}; }
type Options = {forecast?: (value: ReturnType<typeof unavailable>) => unknown; failActive?: boolean; failObserved?: boolean; activeDate?: string};
function transport(options: Options = {}) {
  return vi.fn<typeof fetch>(async input => {
    const url = new URL(String(input)); const release = url.searchParams.get('release_id') ?? status.release_id;
    if (url.pathname.endsWith('data-status')) return options.failActive && !url.searchParams.has('release_id') ?
      new Response('', {status: 503}) : Response.json({...status, release_id: release,
        ...(!url.searchParams.has('release_id') && options.activeDate ? {as_of: options.activeDate} : {})});
    const asOf = url.searchParams.get('as_of') ?? url.searchParams.get('end')!;
    const district = districtSchema.parse(status.districts.find((place: {district_id: string}) => place.district_id === url.searchParams.get('district')));
    if (url.pathname.endsWith('/forecast')) {
      const value = {...unavailable(), district, release_id: release, as_of: asOf,
        reason: asOf < status.as_of ? 'historical_comparison' : release === status.release_id ? 'evaluation_in_progress' : 'release_not_current'};
      const transformed = options.forecast ? options.forecast(value) : value;
      return transformed instanceof Response ? transformed : Response.json(transformed);
    }
    if (options.failObserved) return new Response('', {status: 503});
    if (url.pathname.endsWith('/prices')) return Response.json({...prices, district, release_id: release, as_of: asOf,
      prices: prices.prices.map((row: object) => ({...row, observed_on: addDays(asOf, -1), age_days: 1}))});
    const points = [];
    for (let date = url.searchParams.get('start')!; date <= asOf; date = addDays(date, 1)) points.push({date, median_price: null, premise_count: 0});
    return Response.json({release_id: release, as_of: asOf, rules_version: status.rules_version, district, item: prices.item,
      status: 'unavailable', reason: 'no_observations_in_range', series_kind: 'observed_median', start: points[0].date,
      end: asOf, observed_days: 0, missing_days: points.length, points});
  });
}
const load = (fetcher: typeof fetch, query = '') => loadItemScreen(fetcher, 'http://private-api.test', new URL(`http://web.test/items/1?${query}`), '1');

describe('closed public forecast contract', () => {
  it('accepts only the unavailable fixed-panel response and never an enabled gate or forecast artifact', () => {
    expect(forecastSchema.parse(unavailable()).forecast).toBeNull();
    for (const changes of [{forecast_enabled: true}, {status: 'available'}, {forecast: []}, {forecast: {price: '8.50'}},
      {predicted_price: '8.50'}, {model_path: '/private/model'}, {reason: 'not_enough_history'}, {series_kind: 'store_quote'},
      {item: {...prices.item, predicted_price: '8.50'}}])
      expect(forecastSchema.safeParse({...unavailable(), ...changes}).success).toBe(false);
  });
  it('pins item, district, date and release for the independent forecast request', async () => {
    const fetcher = transport(); const data = await load(fetcher);
    expect(data.forecast?.reason).toBe('evaluation_in_progress');
    const calls = fetcher.mock.calls.map(([input]) => new URL(String(input)));
    const forecast = calls.find(url => url.pathname.endsWith('/forecast'))!;
    expect(forecast.searchParams.get('release_id')).toBe(status.release_id);
    expect(forecast.searchParams.get('district')).toBe('pilot-district-1'); expect(forecast.searchParams.get('as_of')).toBe(status.as_of);
    expect(calls.filter(url => url.pathname.endsWith('data-status'))).toHaveLength(1);
  });
  it.each([
    {item: {...prices.item, unit: '500g'}}, {item: {...prices.item, item: 'Different exact source name'}},
    {item: {...prices.item, item_code: 2}}, {release_id: retained}, {as_of: '2026-11-11'},
    {district: {...prices.district, district_id: 'pilot-district-2'}}, {reason: 'historical_comparison'}, {reason: 'release_not_current'},
    {rules_version: 'another-rules-version'}, {district: {...prices.district, district: 'Wrong source district'}},
    {district: {...prices.district, state: 'Wrong source state'}},
  ])('isolates invalid forecast identity or context %j from valid observations', async changes => {
    const data = await load(transport({forecast: value => ({...value, ...changes})}));
    expect(data.forecast).toBeNull(); expect(data.problems.forecast).toContain('could not be loaded or verified');
    expect(data.prices).not.toBeNull(); expect(data.history).not.toBeNull();
  });
  it('isolates upstream forecast errors, and can still resolve forecast identity when observations fail', async () => {
    const failure = await load(transport({forecast: () => new Response('private diagnostic', {status: 503})}));
    expect(failure.forecast).toBeNull(); expect(failure.prices).not.toBeNull(); expect(JSON.stringify(failure)).not.toContain('private diagnostic');
    const observedFailure = await load(transport({failObserved: true}));
    expect(observedFailure.forecast?.item.unit).toBe('1kg'); expect(observedFailure.prices).toBeNull();
  });
  it('validates historical-first and retained-release reasons against the independent active release', async () => {
    expect((await load(transport(), 'as_of=2026-11-11')).forecast?.reason).toBe('historical_comparison');
    expect((await load(transport(), `release_id=${retained}`)).forecast?.reason).toBe('release_not_current');
    expect((await load(transport(), `release_id=${retained}&as_of=2026-11-11`)).forecast?.reason).toBe('historical_comparison');
    expect((await load(transport({forecast: value => ({...value, reason: 'evaluation_in_progress'})}), `release_id=${retained}`)).forecast).toBeNull();
  });
  it('keeps pinned observations when the independent active-release check fails', async () => {
    const data = await load(transport({failActive: true}), `release_id=${retained}`);
    expect(data.prices).not.toBeNull(); expect(data.history).not.toBeNull(); expect(data.forecast).toBeNull();
  });
  it('fails only forecast validation when active and pinned status disagree on the current comparison day', async () => {
    const data = await load(transport({activeDate: '2026-11-13'}), `release_id=${retained}`);
    expect(data.prices).not.toBeNull(); expect(data.history).not.toBeNull(); expect(data.forecast).toBeNull();
  });
});
