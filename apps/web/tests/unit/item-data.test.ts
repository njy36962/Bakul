import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { dataStatusSchema, historySchema, pricesSchema } from '../../src/lib/contracts';
import { addDays, formatDate, formatMoney } from '../../src/lib/format';
import { loadItemScreen } from '../../src/lib/server/item-data';

const fixture = (name: string) => JSON.parse(readFileSync(
  new URL(`../fixtures/api/pilot/${name}.json`, import.meta.url), 'utf8',
));
const statusFixture = fixture('data-status');
const pricesFixture = fixture('chicken_pilot-district-1_prices');
const historyFixture = fixture('chicken_pilot-district-1_history');
const origin = 'http://private-api.test';
const pageUrl = (query = '') => new URL(`http://localhost/items/1?${query}`);

function makeHistory(url: URL) {
  const start = url.searchParams.get('start')!;
  const end = url.searchParams.get('end')!;
  const points = [];
  for (let day = start; day <= end; day = addDays(day, 1)) {
    points.push(historyFixture.points.find((point: { date: string }) => point.date === day) ??
      { date: day, median_price: null, premise_count: 0 });
  }
  const observed = points.filter((point) => point.median_price !== null).length;
  return { ...historyFixture, start, end, points, observed_days: observed,
    missing_days: points.length - observed, district: { ...historyFixture.district,
      district_id: url.searchParams.get('district')! } };
}

type Transform = (data: any, path: string, url: URL) => any;
function transport(transform?: Transform) {
  return vi.fn<typeof fetch>(async (input) => {
    const url = new URL(String(input));
    let value: unknown = url.pathname.endsWith('data-status') ? structuredClone(statusFixture) :
      url.pathname.endsWith('/prices') ? { ...structuredClone(pricesFixture),
        district: { ...pricesFixture.district, district_id: url.searchParams.get('district')! } } :
      url.pathname.endsWith('/forecast') ? {release_id: statusFixture.release_id, as_of: url.searchParams.get('as_of'),
        rules_version: statusFixture.rules_version, item: pricesFixture.item,
        district: {...pricesFixture.district, district_id: url.searchParams.get('district')!},
        status: 'unavailable', forecast_enabled: false, series_kind: 'fixed_store_panel_median', forecast: null,
        reason: url.searchParams.get('as_of')! < statusFixture.as_of ? 'historical_comparison' : 'evaluation_in_progress'} : makeHistory(url);
    if (transform) value = transform(value, url.pathname, url);
    if (value instanceof Response) return value;
    return Response.json(value);
  });
}

describe('recorded API contract', () => {
  it('accepts the actual saved responses and preserves Decimal strings and missing dates', () => {
    expect(dataStatusSchema.parse(statusFixture).release_id).toBe(statusFixture.release_id);
    expect(pricesSchema.parse(pricesFixture).prices[0].price).toBe('6.79');
    const result = historySchema.parse(historyFixture);
    expect(result.points.find((point) => point.date === '2026-11-08')?.median_price).toBeNull();
  });

  it.each(['NaN', 'Infinity', '-1.00', '0.00'])('rejects invalid price %s', (price) => {
    const value = structuredClone(pricesFixture);
    value.prices[0].price = price;
    expect(pricesSchema.safeParse(value).success).toBe(false);
  });

  it('rejects future or stale rows and fabricated missing-day prices', () => {
    const prices = structuredClone(pricesFixture);
    prices.prices[0].observed_on = '2026-11-13';
    expect(pricesSchema.safeParse(prices).success).toBe(false);
    prices.prices[0].observed_on = '2026-11-01';
    prices.prices[0].age_days = 1;
    expect(pricesSchema.safeParse(prices).success).toBe(false);
    const history = structuredClone(historyFixture);
    const gap = history.points.find((point: { date: string }) => point.date === '2026-11-08');
    gap.median_price = '0.00';
    expect(historySchema.safeParse(history).success).toBe(false);
  });

  it('rejects omitted calendar days rather than drawing a continuous history', () => {
    const history = structuredClone(historyFixture);
    history.points.splice(7, 1);
    expect(historySchema.safeParse(history).success).toBe(false);
  });
});

describe('release-coherent item loading', () => {
  it('loads status first and pins that release for concurrent observed and forecast requests', async () => {
    const fetcher = transport();
    const data = await loadItemScreen(fetcher, origin, pageUrl('days=7'), '1');
    expect(fetcher.mock.calls[0][0].toString()).toBe(`${origin}/api/v1/data-status`);
    expect(data.prices?.total).toBe(39);
    expect(data.history?.points).toHaveLength(7);
    expect(data.asOf).toBe('2026-11-12');
    for (const [input] of fetcher.mock.calls.slice(1)) {
      const url = new URL(String(input));
      expect(url.searchParams.get('release_id')).toBe(statusFixture.release_id);
      expect(url.searchParams.get('district')).toBe('pilot-district-1');
    }
  });

  it('uses the requested district and explicit historical comparison date', async () => {
    const fetcher = transport((data, path, url) => {
      if (path.endsWith('/prices')) return { ...data, as_of: url.searchParams.get('as_of'),
        status: 'unavailable', reason: 'no_fresh_observations', total: 0, prices: [] };
      return data;
    });
    const data = await loadItemScreen(fetcher, origin,
      pageUrl('district=pilot-district-2&days=7&as_of=2026-11-03'), '1');
    expect(data.asOf).toBe('2026-11-03');
    expect(data.districtId).toBe('pilot-district-2');
    expect(data.prices?.status).toBe('unavailable');
    expect(data.history?.end).toBe('2026-11-03');
  });

  it('keeps stale results unavailable without silently moving the date backwards', async () => {
    const fetcher = transport((data, path) => path.endsWith('data-status') ?
      { ...data, as_of: '2026-11-20', status: 'stale', source_age_days: 9 } :
      path.endsWith('/prices') ? { ...data, as_of: '2026-11-20', status: 'unavailable',
        reason: 'no_fresh_observations', total: 0, prices: [] } : data);
    const data = await loadItemScreen(fetcher, origin, pageUrl('days=7'), '1');
    expect(data.asOf).toBe('2026-11-20');
    expect(data.status?.status).toBe('stale');
    expect(data.prices?.prices).toEqual([]);
  });

  it('keeps valid history when store prices fail, without substituting data', async () => {
    const fetcher = transport((data, path) => path.endsWith('/prices') ?
      new Response('upstream unavailable', { status: 503 }) : data);
    const data = await loadItemScreen(fetcher, origin, pageUrl(), '1');
    expect(data.history).not.toBeNull();
    expect(data.prices).toBeNull();
    expect(data.problems.prices).toContain('could not be loaded');
  });

  it('returns an actionable complete-outage state without leaking the API origin', async () => {
    const fetcher = transport(() => new Response('private diagnostic details', { status: 503 }));
    const data = await loadItemScreen(fetcher, origin, pageUrl(), '1');
    expect(data.prices).toBeNull();
    expect(data.history).toBeNull();
    expect(data.problems.status).toContain('try again');
    expect(JSON.stringify(data)).not.toContain('private-api.test');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('rejects mismatched release context and unit drift instead of mixing responses', async () => {
    let data = await loadItemScreen(transport((value, path) => path.endsWith('/prices') ?
      { ...value, release_id: '00000000-0000-0000-0000-000000000000' } : value), origin, pageUrl(), '1');
    expect(data.prices).toBeNull();
    data = await loadItemScreen(transport((value, path) => path.endsWith('/prices') ?
      { ...value, item: { ...value.item, unit: '500g' } } : value), origin, pageUrl(), '1');
    expect(data.prices).toBeNull();
    expect(data.history).toBeNull();
  });

  it.each(['days=9', 'as_of=2026-02-30', 'as_of=2099-01-01', 'district=unknown'])(
    'rejects unsupported URL state %s', async (query) => {
      const fetcher = transport();
      const data = await loadItemScreen(fetcher, origin, pageUrl(query), '1');
      expect(data.invalidQuery).not.toBeNull();
      expect(data.prices).toBeNull();
      expect(fetcher.mock.calls.every(([input]) => String(input).endsWith('data-status'))).toBe(true);
    },
  );
});

describe('display values', () => {
  it('formats Malaysian calendar days and preserves median half-sen precision', () => {
    expect(formatDate('2026-11-12', true)).toContain('12 Nov 2026');
    expect(formatMoney('9.495', true)).toContain('9.495');
    expect(formatMoney('6.79')).toContain('6.79');
    expect(addDays('2026-11-01', -1)).toBe('2026-10-31');
  });
});
