import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { catalogueSchema } from '../../src/lib/contracts';
import { loadCatalogue } from '../../src/lib/server/catalogue-data';
import { loadItemScreen } from '../../src/lib/server/item-data';
import { catalogueUrl, itemUrl } from '../../src/lib/format';

const status = JSON.parse(readFileSync(new URL(
  '../fixtures/api/pilot/data-status.json', import.meta.url), 'utf8'));
const item = { item_code: 1110, item: 'TELUR AYAM GRED B', unit: '30 biji', item_group: 'Fresh',
  item_category: 'TELUR', lowest_price: '12.00', fresh_premise_count: 4,
  last_observed_on: '2026-11-11', status: 'available' };
const catalogue = { release_id: status.release_id, as_of: status.as_of, rules_version: status.rules_version,
  district: status.districts[0], max_age_days: 3, q: '', category: null, total: 1, limit: 25,
  next_cursor: null, categories: [{ category: 'TELUR', total: 1 }], items: [item] };
const origin = 'http://private-api.test';
type Transform = (value: any, url: URL) => unknown;
function transport(transform?: Transform) {
  return vi.fn<typeof fetch>(async (input) => {
    const url = new URL(String(input));
    let value: unknown = url.pathname.endsWith('data-status') ? structuredClone(status) :
      url.pathname.endsWith('locations') ? { ...status, states: ['Johor', 'Perak'] } :
      { ...structuredClone(catalogue), q: (url.searchParams.get('q') || '').toLowerCase(),
        category: url.searchParams.get('category'), as_of: url.searchParams.get('as_of'),
        district: status.districts.find((d: { district_id: string }) => d.district_id === url.searchParams.get('district')) };
    if (transform) value = transform(value, url);
    return value instanceof Response ? value : Response.json(value);
  });
}
const page = (query = '') => new URL(`http://localhost/?${query}`);

describe('catalogue loading and URL state', () => {
  it('pins locations and search to status release and preserves exact egg units', async () => {
    const fetcher = transport();
    const result = await loadCatalogue(fetcher, origin, page('q=AYAM&category=TELUR'));
    expect(result.problem).toBeNull();
    expect(result.catalogue?.items[0].unit).toBe('30 biji');
    for (const [input] of fetcher.mock.calls.slice(1)) {
      expect(new URL(String(input)).searchParams.get('release_id')).toBe(status.release_id);
    }
  });
  it('preserves district and historical date without adjusting the comparison date', async () => {
    const result = await loadCatalogue(transport((value, url) => url.pathname.endsWith('/items') ?
      { ...value, items: [{ ...item, status: 'unavailable', lowest_price: null,
        fresh_premise_count: 0, last_observed_on: null }] } : value), origin,
    page('district=pilot-district-2&as_of=2026-10-01'));
    expect(result.catalogue?.as_of).toBe('2026-10-01');
    expect(result.catalogue?.district.district).toBe('Kinta');
    expect(result.catalogue?.items[0].lowest_price).toBeNull();
  });
  it('keeps empty results and stale data distinct from transport errors', async () => {
    const empty = await loadCatalogue(transport((value, url) => url.pathname.endsWith('/items') ?
      { ...value, items: [], total: 0 } : value), origin, page());
    expect(empty.catalogue?.total).toBe(0);
    expect(empty.problem).toBeNull();
    const stale = await loadCatalogue(transport((value, url) => url.pathname.endsWith('data-status') ?
      { ...value, status: 'stale' } : value), origin, page());
    expect(stale.status?.status).toBe('stale');
    const failed = await loadCatalogue(transport(() => new Response('secret', { status: 503 })), origin, page());
    expect(failed.problem).toContain('try again');
    expect(JSON.stringify(failed)).not.toContain('secret');
    expect(failed.catalogue).toBeNull();
  });
  it.each(['q=' + 'x'.repeat(121), 'as_of=2026-02-30', 'release_id=invalid',
    'as_of=2099-01-01', 'district=unknown', 'cursor='])(
    'rejects invalid URL state %s', async (query) => {
      const result = await loadCatalogue(transport(), origin, page(query));
      expect(result.invalidQuery).not.toBeNull();
      expect(result.catalogue).toBeNull();
    });
  it.each(['release_id', 'as_of', 'q', 'district'])('rejects mismatched response %s', async (field) => {
    const result = await loadCatalogue(transport((value, url) => url.pathname.endsWith('/items') ?
      { ...value, [field]: field === 'district' ? status.districts[1] : field === 'as_of' ?
        '2026-11-10' : field === 'release_id' ? '00000000-0000-0000-0000-000000000000' : 'other' } : value), origin, page());
    expect(result.problem).not.toBeNull();
    expect(result.catalogue).toBeNull();
  });
  it('rejects zero prices, stale summaries and inconsistent store counts', () => {
    for (const change of [{ lowest_price: '0.00' }, { fresh_premise_count: 0 },
      { last_observed_on: '2026-11-01' }, { last_observed_on: '2026-11-13' }]) {
      expect(catalogueSchema.safeParse({ ...catalogue, items: [{ ...item, ...change }] }).success).toBe(false);
    }
  });
  it('keeps page navigation and item links pinned without arbitrary return URLs', async () => {
    const result = await loadCatalogue(transport(), origin,
      page(`q=ayam&category=TELUR&cursor=opaque&release_id=${status.release_id}`));
    expect(result.backUrl).toContain('q=ayam');
    expect(result.backUrl).not.toContain('cursor');
    const href = itemUrl(1110, 'pilot-district-2', 30, status.as_of,
      { q: 'ayam', category: 'TELUR', release_id: status.release_id });
    expect(href).toContain('release_id=');
    expect(href).toContain('q=ayam');
    expect(catalogueUrl({ district: 'pilot-district-1', as_of: status.as_of, q: '<&' })).toContain('q=%3C%26');
  });
  it('rejects a status response from another release on an explicitly pinned item link', async () => {
    const result = await loadItemScreen(transport(), origin,
      new URL('http://localhost/items/1110?release_id=00000000-0000-0000-0000-000000000000'), '1110');
    expect(result.problems.status).not.toBeNull();
    expect(result.prices).toBeNull();
  });
});
