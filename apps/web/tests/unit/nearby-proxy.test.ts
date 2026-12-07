import {readFileSync} from 'node:fs';
import {expect, it, vi} from 'vitest';
vi.mock('$app/env/private', () => ({BAKUL_BIJAK_API_ORIGIN: 'http://api.test', BAKUL_API_ORIGIN: 'http://legacy.test'}));
import {POST} from '../../src/routes/basket/compare/+server.ts';
import {GET} from '../../src/routes/basket/store-locations/+server.ts';

const fixture = () => JSON.parse(readFileSync(new URL('../fixtures/api/basket/example.json', import.meta.url), 'utf8').replace(/^\uFEFF/, ''));
const origin = {latitude: 1.5, longitude: 103.7, radius_km: 5};
function comparison() {
  const value = fixture();
  for (const store of [...value.complete_stores, ...value.partial_stores]) store.distance_km = 1;
  const within = value.complete_count + value.partial_count + value.unavailable_count;
  value.nearby = {origin_latitude: 1.5, origin_longitude: 103.7, radius_km: 5,
    district_store_count: within + 30, verified_location_count: within + 10, excluded_location_count: 20,
    within_radius_count: within, outside_radius_count: 10, distance_method: 'great_circle', navigation_available: false};
  return value;
}
function body() {
  const source = fixture();
  return {district: source.district.district_id, as_of: source.as_of, release_id: source.release_id,
    nearby: origin, items: source.items.map((entry: {item: {item_code: number; item: string; unit: string}; quantity: string}) =>
      ({item_code: entry.item.item_code, quantity: entry.quantity, expected_item: entry.item.item, expected_unit: entry.item.unit}))};
}
async function post(fetcher: typeof fetch) {
  return POST({url: new URL('http://web.test/basket/compare'), request: new Request('http://web.test/basket/compare', {
    method: 'POST', headers: {'content-type': 'application/json', origin: 'http://web.test'}, body: JSON.stringify(body()),
  }), fetch: fetcher} as Parameters<typeof POST>[0]);
}
it('forwards nearby only inside a POST body and marks validated replies no-store', async () => {
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json(comparison()));
  const response = await post(fetcher);
  expect(response.status).toBe(200); expect(response.headers.get('cache-control')).toBe('no-store');
  expect(String(fetcher.mock.calls[0][0])).toBe('http://api.test/api/v1/basket/compare');
  expect(JSON.parse(String(fetcher.mock.calls[0][1]?.body)).nearby).toEqual(origin);
});
it('rejects mismatched nearby echo rather than displaying another origin result', async () => {
  const value = comparison(); value.nearby.origin_longitude = 104;
  const response = await post(vi.fn<typeof fetch>().mockResolvedValue(Response.json(value)));
  expect(response.status).toBe(503); expect(response.headers.get('cache-control')).toBe('no-store');
});
it('validates reviewed-store context and excludes arbitrary query fields before forwarding', async () => {
  const source = fixture();
  const value = {release_id: source.release_id, as_of: source.as_of, rules_version: source.rules_version,
    district: source.district, total_stores: 2, verified_count: 0, excluded_count: 2, locations: []};
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json(value));
  const url = new URL(`http://web.test/basket/store-locations?district=${source.district.district_id}&release_id=${source.release_id}`);
  const response = await GET({url, fetch: fetcher} as unknown as Parameters<typeof GET>[0]);
  expect(response.status).toBe(200); expect(response.headers.get('cache-control')).toBe('no-store');
  expect(String(fetcher.mock.calls[0][0])).toContain('/api/v1/store-locations?district=');
  url.searchParams.set('latitude', '1.5'); fetcher.mockClear();
  expect((await GET({url, fetch: fetcher} as unknown as Parameters<typeof GET>[0])).status).toBe(422);
  expect(fetcher).not.toHaveBeenCalled();
});
