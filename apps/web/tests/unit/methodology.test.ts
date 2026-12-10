import {readFileSync} from 'node:fs';
import {expect, it, vi} from 'vitest';
import {loadMethodology} from '../../src/lib/server/methodology-data.ts';

const saved = (name: string) => JSON.parse(readFileSync(new URL(`../fixtures/api/${name}.json`, import.meta.url), 'utf8'));
const status = saved('pilot/data-status');
const catalogue = saved('catalogue/pilot-district-1');

function transport(change?: (body: any, url: URL) => unknown) {
  return vi.fn<typeof fetch>(async input => {
    const url = new URL(String(input));
    const body = url.pathname.endsWith('data-status') ? status :
      url.pathname.endsWith('store-locations') ? {
        release_id: status.release_id, as_of: status.as_of, rules_version: status.rules_version,
        district: catalogue.district, total_stores: 65, verified_count: 0, estimated_count: 0, excluded_count: 65, locations: [],
      } : {...catalogue, as_of: url.searchParams.get('as_of')};
    const value = change ? change(structuredClone(body), url) : body;
    return value instanceof Response ? value : Response.json(value);
  });
}

const load = (fetcher: typeof fetch, query = '') =>
  loadMethodology(fetcher, 'http://private-api.test', new URL(`http://web.test/about-data?${query}`));

it('pins coverage and store-location reads to the loaded release without requesting retired model performance', async () => {
  const fetcher = transport();
  const data = await load(fetcher);
  expect(data.status).not.toBeNull();
  expect(data.catalogue?.total).toBe(25);
  expect(data.storeLocations?.total_stores).toBe(65);
  for (const [input] of fetcher.mock.calls) {
    const url = new URL(String(input));
    expect(url.pathname).not.toContain('model-performance');
    if (url.pathname.endsWith('items') || url.pathname.endsWith('store-locations')) {
      expect(url.searchParams.get('release_id')).toBe(status.release_id);
    }
  }
});

it('handles a price-database failure cleanly without leaking private error text', async () => {
  const data = await load(transport(() => new Response('private details', {status: 503})));
  expect(data.problems.source).not.toBeNull();
  expect(data.status).toBeNull();
  expect(JSON.stringify(data)).not.toContain('private details');
});

it('rejects mixed coverage releases independently of data status', async () => {
  const data = await load(transport((body, url) =>
    url.pathname.endsWith('items') ? {...body, release_id: '00000000-0000-4000-8000-000000000001'} : body));
  expect(data.catalogue).toBeNull();
  expect(data.problems.coverage).not.toBeNull();
  expect(data.status).not.toBeNull();
});

it('rejects invalid comparison dates before calling upstream services', async () => {
  const fetcher = transport();
  const data = await load(fetcher, 'as_of=2026-02-30');
  expect(data.invalidQuery).not.toBeNull();
  expect(data.status).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});
