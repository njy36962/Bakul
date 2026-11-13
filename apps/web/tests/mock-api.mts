// Dedicated localhost fixtures for UI tests; the user's preview uses the real API.
import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';
import type { Catalogue, DataStatus, History, HistoryPoint, Locations, Prices } from '../src/lib/contracts.ts';

const fixture = <T,>(name: string): T => JSON.parse(readFileSync(
  new URL(`./fixtures/api/pilot/${name}.json`, import.meta.url), 'utf8'));
const status = fixture<DataStatus>('data-status');
const prices: Record<string, Prices> = {
  'pilot-district-1': fixture('chicken_pilot-district-1_prices'),
  'pilot-district-2': fixture('chicken_pilot-district-2_prices'),
};
const histories: Record<string, History> = {
  'pilot-district-1': fixture('chicken_pilot-district-1_history'),
  'pilot-district-2': fixture('chicken_pilot-district-2_history'),
};
const recorded = <T,>(name: string): T => JSON.parse(readFileSync(
  new URL(`./fixtures/api/catalogue/${name}.json`, import.meta.url), 'utf8'));
const locations = recorded<Locations>('locations');
const catalogues: Record<string, Catalogue> = {
  'pilot-district-1': recorded('pilot-district-1'),
  'pilot-district-2': recorded('pilot-district-2'),
};
// Media files and credits are reviewed real assets; these UUIDs are fixture identities.
const mediaManifest = JSON.parse(readFileSync(new URL('../../../configs/media_manifest.json', import.meta.url), 'utf8'));
function imageFor(item: Catalogue['items'][number]) {
  const binding = mediaManifest.items.find((entry: { item_code: number; expected_item: string; expected_unit: string }) =>
    entry.item_code === item.item_code && entry.expected_item === item.item && entry.expected_unit === item.unit);
  if (!binding?.asset || mode === 'no-media') return null;
  const asset = binding.asset;
  return { asset_id: `00000000-0000-4000-8000-${String(item.item_code).padStart(12, '0')}`,
    kind: asset.kind, alt: asset.alt, title: asset.title, author: asset.author,
    source_url: asset.source_url, license_name: asset.license_name,
    license_url: asset.license_url, changes: asset.changes,
    variants: asset.variants.map((variant: { object_key: string; width: number; height: number }) =>
      ({ url: `/media/${variant.object_key}`, width: variant.width, height: variant.height })),
  };
}
const addDays = (value: string, days: number) => {
  const date = new Date(`${value}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
};
let mode = 'normal';

createServer(async (req, res) => {
  const url = new URL(req.url ?? '/', 'http://127.0.0.1:18181');
  res.setHeader('Content-Type', 'application/json');
  const respond = (value: unknown, code = 200) => { res.statusCode = code; res.end(JSON.stringify(value)); };
  if (url.pathname === '/health') return respond({ ok: true });
  if (url.pathname === '/test-state' && req.method === 'POST') {
    let body = ''; for await (const chunk of req) body += chunk;
    mode = JSON.parse(body).mode;
    return respond({ mode });
  }
  if (mode === 'outage') return respond({ error: { code: 'database_unavailable' } }, 503);
  if (url.pathname.endsWith('data-status')) {
    return respond(mode === 'stale' ? { ...status, status: 'stale', as_of: '2026-11-20', source_age_days: 9 } : status);
  }
  if (mode === 'slow') await new Promise((resolve) => setTimeout(resolve, 650));
  if (url.pathname.endsWith('/locations')) return respond(mode === 'stale' ?
    { ...locations, as_of: '2026-11-20' } : locations);
  const district = url.searchParams.get('district') || 'pilot-district-1';
  if (!prices[district]) return respond({ error: { code: 'unknown_district' } }, 404);
  if (url.pathname === '/api/v1/items') {
    const base = catalogues[district];
    const q = (url.searchParams.get('q') || '').trim().toLowerCase();
    const category = url.searchParams.get('category');
    const asOf = url.searchParams.get('as_of') || status.as_of;
    const unavailable = ['stale', 'empty'].includes(mode);
    const matches = base.items.filter((item) => (!q || item.item.toLowerCase().includes(q) ||
      String(item.item_code).includes(q)) && (!category || item.item_category === category));
    const after = Number(url.searchParams.get('cursor') || 0);
    const limit = mode === 'paged' ? 2 : 25;
    return respond({ ...base, q, category, as_of: asOf, total: matches.length, limit,
      next_cursor: matches.length > after + limit ? String(after + limit) : null,
      items: matches.slice(after, after + limit).map((item) => ({ ...item, image: imageFor(item),
        status: unavailable ? 'unavailable' : item.status,
        lowest_price: unavailable ? null : item.lowest_price,
        fresh_premise_count: unavailable ? 0 : item.fresh_premise_count,
        last_observed_on: unavailable ? '2026-11-11' : addDays(asOf, -1),
      })) });
  }
  const code = Number(url.pathname.match(/\/items\/(\d+)/)?.[1] || '1');
  const sourceIdentity = catalogues[district].items.find((item) => item.item_code === code);
  if (!sourceIdentity) return respond({ error: { code: 'unknown_item' } }, 404);
  const identity = { ...sourceIdentity, image: imageFor(sourceIdentity) };
  if (url.pathname.endsWith('/prices')) {
    if (mode === 'partial') return respond({ error: { code: 'database_unavailable' } }, 503);
    const asOf = url.searchParams.get('as_of') ?? status.as_of;
    const base = prices[district];
    const unavailable = ['stale', 'empty'].includes(mode);
    // Test dates are synthetic. Values/premise labels originate in saved public examples.
    return respond({ ...base, item: identity, as_of: asOf, status: unavailable ? 'unavailable' : 'available',
      total: unavailable ? 0 : base.total, reason: unavailable ? 'no_fresh_observations' : null,
      prices: unavailable ? [] : base.prices.map((row) => ({
        ...row, observed_on: addDays(asOf, -1), age_days: 1,
      })) });
  }
  if (url.pathname.endsWith('/history')) {
    const start = url.searchParams.get('start') ?? '2026-11-01';
    const end = url.searchParams.get('end') ?? status.as_of;
    const base = histories[district]; const points: HistoryPoint[] = [];
    for (let day = start; day <= end; day = addDays(day, 1)) {
      points.push(mode === 'empty' ? { date: day, median_price: null, premise_count: 0 } :
        base.points.find((point) => point.date === day) || { date: day, median_price: null, premise_count: 0 });
    }
    const observed = points.filter((point) => point.median_price !== null).length;
    return respond({ ...base, item: identity, start, end, points, observed_days: observed,
      missing_days: points.length - observed, status: observed ? 'available' : 'unavailable',
      reason: observed ? null : 'no_observations_in_range' });
  }
  respond({ error: { code: 'not_found' } }, 404);
}).listen(18181, '127.0.0.1');
