// Dedicated localhost fixtures for UI tests; the user's preview uses the real API.
import { createServer } from 'node:http';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import type { Catalogue, DataStatus, History, HistoryPoint, Locations, Prices } from '../src/lib/contracts.ts';

const quantityRules = JSON.parse(readFileSync(new URL('../../../configs/basket_quantities.json', import.meta.url), 'utf8'));
function quantityRule(item: Catalogue['items'][number]) {
  const entry = quantityRules.items.find((rule: {item_code: number; item: string; unit: string}) =>
    rule.item_code === item.item_code && rule.item === item.item && rule.unit === item.unit);
  return {min: entry?.step ?? '1', max: '100', step: entry?.step ?? '1', reviewed: Boolean(entry)};
}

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
const stateAreas = locations.districts.map(({district_id, state}) => {
  const id = 'state-' + createHash('sha256').update(state).digest('hex').slice(0, 20);
  const district = {district_id: id, state, district: state};
  catalogues[id] = {...catalogues[district_id], district};
  prices[id] = {...prices[district_id], district};
  histories[id] = {...histories[district_id], district};
  return district;
});
locations.state_areas = status.state_areas = stateAreas;
const englishNames = new Map<number, {item: string; unit: string; en: string}>(
  (JSON.parse(readFileSync(new URL('../../../configs/item_translations.json', import.meta.url), 'utf8')) as
    {item_code: number; item: string; unit: string; en: string}[]).map(entry => [entry.item_code, entry]),
);
// Media files and credits are reviewed real assets; these UUIDs are fixture identities.
const mediaManifest = JSON.parse(readFileSync(new URL('../../../configs/media_manifest.json', import.meta.url), 'utf8'));
const brandManifest = JSON.parse(readFileSync(new URL('../../../configs/store_brands.json', import.meta.url), 'utf8'));
// Explicit synthetic branch scenarios only; production uses reviewed exact DB bindings.
function fixtureChain(id: string) {
  const chain = brandManifest.chains.find((entry: {chain_id: string}) => entry.chain_id === id)!;
  const asset = chain.logo;
  return {chain_id: chain.chain_id,chain_name: chain.chain_name,logo: asset ? {
    ...asset,asset_id: `00000000-0000-4000-8000-${String(brandManifest.chains.indexOf(chain)+1).padStart(12,'0')}`,
    variants: asset.variants.map((variant: {object_key: string; width: number; height: number}) =>
      ({url:`/media/${variant.object_key}`,width:variant.width,height:variant.height})),
  } : null};
}
function brandScenario(index: number) {
  if(mode.startsWith('brands-remaining')) {
    const ids=['aeon-big','billion','cold-storage','hero-market','hwa-thai','maslee','nsk-trade-city','segi-fresh','target-supermarket','v-segar-mart'];
    if(index>=ids.length)return {premise:'Independent neighbourhood grocery',chain:null};
    const offset=Number(mode.match(/^brands-remaining-(\d+)/)?.[1]??0);
    const id=ids[(index+offset)%ids.length];
    return {premise:brandManifest.premises.find((entry:{chain_id:string|null})=>entry.chain_id===id)!.expected_premise,chain:fixtureChain(id)};
  }
  if(mode.includes('expansion')) {
    if(index===0)return {premise:'TF VALUE MART U-MALL PULAI UTAMA',chain:fixtureChain('tf-value-mart')};
    if(index===1)return {premise:'MASLEE EXPRESS BANDAR BARU UDA',chain:fixtureChain('maslee-express')};
    if(index===2)return {premise:'MASLEE LARKIN IDAMAN',chain:{...fixtureChain('maslee'),logo:null}};
    return {premise:'Independent grocery store with a long source name',chain:null};
  }
  if(index===0)return {premise:'MYDIN HYPERMARKET MUTIARA RINI',chain:fixtureChain('mydin')};
  if(index===1)return {premise:'ECONSAVE PERMAS JAYA',chain:fixtureChain('econsave')};
  if(index===2)return {premise:'Independent neighbourhood grocery store with a long source name',chain:null};
  return {premise:'AEON BIG FALIM',chain:{...fixtureChain('aeon-big'),logo:null}};
}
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
const today = () => new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kuala_Lumpur', year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
const reviewedStores = [1, 2, 3].map((code) => ({
  premise_code: code, premise: code === 1 ? 'Reviewed Starting Store with a Long Exact Source Name in Johor Bahru' : `Reviewed Store ${code}`,
  address: 'Jalan Pasar, Johor Bahru, Johor. Fixture address for wrapped mobile verification.',
  latitude: 1.5 + (code - 1) * 0.036, longitude: 103.7, reviewed_on: '2026-11-17', precision: 'building',
  source_name: 'Explicit test fixture location', source_url: 'https://example.com/reviewed-fixture',
}));
function distance(origin: {latitude: number; longitude: number}, target: {latitude: number; longitude: number}): number {
  const radians = (degrees: number) => degrees * Math.PI / 180;
  const lat = radians(target.latitude - origin.latitude), lon = radians(target.longitude - origin.longitude);
  const value = Math.sin(lat / 2) ** 2 + Math.cos(radians(origin.latitude)) * Math.cos(radians(target.latitude)) * Math.sin(lon / 2) ** 2;
  return 6371.0088 * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value));
}
function navigation(target: {latitude: number; longitude: number}) {
  const destination = `${target.latitude},${target.longitude}`;
  return {google_maps: `https://www.google.com/maps/dir/?api=1&destination=${destination}`,
    waze: `https://www.waze.com/ul?ll=${destination}&navigate=yes`};
}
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
  if (mode === 'methodology-source-error') return respond({error: {message: 'Source database unavailable'}}, 503);
  if (mode === 'outage') return respond({ error: { code: 'database_unavailable' } }, 503);
  if (url.pathname.endsWith('data-status')) {
    if (mode.startsWith('methodology')) return respond({...status, as_of: today(), last_successful_job_at: new Date().toISOString(),
      published_at: addDays(today(), -1) + 'T08:00:00+08:00', max_observed_on: addDays(today(), mode === 'methodology-stale' ? -9 : -1),
      ...(mode === 'methodology-stale' ? {status: 'stale', source_age_days: 9} : {})});
    if (mode.startsWith('nearby')) return respond({...status, as_of: today(), source_age_days: mode.includes('stale') ? 9 : 1,
      status: mode.includes('stale') ? 'stale' : 'available', max_observed_on: addDays(today(), mode.includes('stale') ? -9 : -1)});
    return respond(mode === 'stale' || mode === 'methodology-stale' ? { ...status, status: 'stale', as_of: '2026-11-20', source_age_days: 9 } : status);
  }
  if (url.pathname === '/api/v1/store-locations') {
    if (mode === 'nearby-locations-error') return respond({error: {message: 'Fixture locations unavailable'}}, 503);
    if (mode === 'nearby-locations-slow') await new Promise(resolve => setTimeout(resolve, 650));
    const district = url.searchParams.get('district') ?? 'pilot-district-1';
    const entries = mode === 'nearby-no-locations' ? [] : reviewedStores.map(store =>
      mode === 'nearby-estimated' && store.premise_code === 1 ? {...store, precision: 'approximate'} : store);
    const estimated = entries.filter(store => store.precision === 'approximate').length;
    return respond({release_id: status.release_id, rules_version: status.rules_version, as_of: mode.startsWith('nearby') || mode.startsWith('methodology') ? today() : mode === 'stale' ? '2026-11-20' : status.as_of,
      district: catalogues[district].district, total_stores: 3, verified_count: entries.length - estimated, estimated_count: estimated, excluded_count: 3 - entries.length, locations: entries});
  }
  if (mode === 'slow') await new Promise((resolve) => setTimeout(resolve, 650));
  if (url.pathname === '/api/v1/basket/items') {
    if (mode === 'basket-items-error') return respond({error: {message: 'Saved items unavailable'}}, 503);
    if (mode === 'basket-items-slow') await new Promise(resolve => setTimeout(resolve, 1200));
    const codes = new Set(url.searchParams.getAll('item_code').map(Number));
    const items = catalogues['pilot-district-1'].items.filter(item => codes.has(item.item_code))
      .map(item => ({...item, image: imageFor(item), quantity_rule: quantityRule(item)}));
    return respond({release_id: url.searchParams.get('release_id'), items});
  }
  if (url.pathname === '/api/v1/basket/compare' && req.method === 'POST') {
    let raw = ''; for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    if (mode === 'nearby-slow') await new Promise(resolve => setTimeout(resolve, 650));
    if (mode === 'basket-error') return respond({error: {message: 'Recorded prices are temporarily unavailable.'}}, 503);
    const district = body.district;
    const base = catalogues[district];
    const items = body.items.map((line: {item_code: number; quantity: string}) => {
      const source = base.items.find(item => item.item_code === line.item_code)!;
      return {item: {...source, image: imageFor(source), quantity_rule: quantityRule(source)}, quantity: line.quantity};
    }).sort((a: {item: {item_code: number}}, b: {item: {item_code: number}}) => a.item.item_code - b.item.item_code);
    const absent = ['stale', 'empty', 'nearby-stale'].includes(mode);
    const partialOnly = ['partial','brands-partial','brands-expansion-partial', 'nearby-partial'].includes(mode);
    const estimated = mode === 'nearby-estimated';
    const eligible = body.nearby ? reviewedStores.filter(store => mode !== 'nearby-no-locations' && distance(body.nearby, store) <= body.nearby.radius_km) : reviewedStores;
    const stores = [1, 2, 3].filter(code => !body.nearby || eligible.some(store => store.premise_code === code)).map(store => {
      const lines = items.map((entry: {item: {item_code: number}; quantity: string}, index: number) => {
        const known = !absent && (partialOnly ? index === store - 1 : store !== 3 || index === 0 && items.length > 1);
        const price = entry.item.item_code === 1 ? 10 : entry.item.item_code === 1110 ? 12 : 2.3;
        const unitPrice = price + (store === 2 ? 1 : store === 3 ? -1 : 0);
        return {item_code: entry.item.item_code, unit_price: known ? unitPrice.toFixed(2) : null,
          line_total: known ? (unitPrice * Number(entry.quantity)).toFixed(2) : null,
          observed_on: known ? addDays(body.as_of, -1) : null, age_days: known ? 1 : null};
      });
      const known = lines.filter((line: {unit_price: string | null}) => line.unit_price !== null);
      const subtotal = known.length ? known.reduce((sum: number, line: {line_total: string}) => sum + Number(line.line_total), 0).toFixed(2) : null;
      return {premise_code: store, premise: store === 1 ? 'Pasaraya Johor Bahru Long Store Name for Wrapped Mobile Results' : `Store ${store}`,
        distance_km: body.nearby ? Number(distance(body.nearby, reviewedStores[store - 1]).toFixed(3)) : null,
        estimated_location: Boolean(body.nearby && estimated && store === 1),
        directions: body.nearby && body.as_of === today() && !(estimated && store === 1) ? navigation(reviewedStores[store - 1]) : null,
        chain:null,...(mode.startsWith('brands')?brandScenario(store-1):{}),
        address: 'Jalan Pasar, Taman Perumahan, Johor Bahru, Johor. A long address that must wrap without page overflow.', premise_type: 'Supermarket',
        covered_count: known.length, missing_item_codes: lines.filter((line: {unit_price: string | null}) => line.unit_price === null).map((line: {item_code: number}) => line.item_code),
        total: known.length === items.length ? subtotal : null, subtotal, rank: null, lines};
    });
    const complete = stores.filter(store => store.total !== null).sort((a, b) => Number(a.total) - Number(b.total) || a.premise_code - b.premise_code)
      .map((store, index) => ({...store, rank: index + 1}));
    const partial = stores.filter(store => store.total === null && store.covered_count > 0);
    const multiLines = items.map((entry: {item: {item_code: number}}, index: number) => {
      const candidates = stores.filter(store => store.lines[index].unit_price !== null)
        .sort((a, b) => Number(a.lines[index].unit_price) - Number(b.lines[index].unit_price) || a.premise_code - b.premise_code);
      const selected = candidates[0];
      return {...(selected?.lines[index] ?? stores[0]?.lines[index] ?? {item_code: entry.item.item_code, unit_price: null,
        line_total: null, observed_on: null, age_days: null}), premise_code: selected?.premise_code ?? null,
        premise: selected?.premise ?? null,chain:selected?.chain??null};
    });
    const missing = multiLines.filter((line: {unit_price: string | null}) => line.unit_price === null).map((line: {item_code: number}) => line.item_code);
    const multiSubtotal = missing.length < items.length ? multiLines.reduce((sum: number, line: {line_total: string | null}) => sum + Number(line.line_total ?? 0), 0).toFixed(2) : null;
    return respond({release_id: body.release_id, as_of: body.as_of, rules_version: base.rules_version,
      nearby: body.nearby ? {origin_latitude: body.nearby.latitude, origin_longitude: body.nearby.longitude,
        radius_km: body.nearby.radius_km, district_store_count: 3, verified_location_count: mode === 'nearby-no-locations' ? 0 : estimated ? 2 : 3,
        estimated_location_count: estimated ? 1 : 0, estimated_within_radius_count: estimated && eligible.some(store => store.premise_code === 1) ? 1 : 0,
        excluded_location_count: mode === 'nearby-no-locations' ? 3 : 0, within_radius_count: eligible.length,
        outside_radius_count: mode === 'nearby-no-locations' ? 0 : 3 - eligible.length,
        distance_method: 'great_circle', navigation_available: body.as_of === today()} : null,
      basket_rules_version: 'basket-v1-fixture', district: base.district, max_age_days: 7,
      status: complete.length ? 'available' : partial.length ? 'partial' : 'unavailable', items,
      complete_stores: complete, partial_stores: partial, complete_count: complete.length,
      partial_count: partial.length, unavailable_count: stores.length - complete.length - partial.length,
      limit: body.limit ?? 25, has_more_complete: false, has_more_partial: false,
      multi_store: {status: missing.length === 0 ? 'complete' : missing.length < items.length ? 'partial' : 'unavailable',
        total: missing.length ? null : multiSubtotal, subtotal: multiSubtotal, covered_count: items.length - missing.length,
        missing_item_codes: missing, store_count: new Set(multiLines.filter((line: {premise_code: number | null}) => line.premise_code !== null).map((line: {premise_code: number}) => line.premise_code)).size, lines: multiLines}});
  }
  if (url.pathname === '/api/v1/chat/status' && req.method === 'GET') {
    const offline = mode === 'chat-offline' || mode === 'chat-error';
    return respond({
      ready: !offline,
      index_loaded: true,
      corpus_id: 'bakul-bijak-public-v1',
      index_build_id: 'bakul-bijak-public-v1-heading_aware-fixture',
      retrieval_method: 'hybrid_rerank',
      chat_model: 'qwen3:1.7b',
      embed_model: 'qwen3-embedding:0.6b',
      ollama_reachable: !offline,
    });
  }
  if (url.pathname === '/api/v1/chat' && req.method === 'POST') {
    let raw = '';
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw || '{}');
    const lang: 'en' | 'ms' = body.language === 'ms' ? 'ms' : 'en';
    const msg = String(body.message || '').trim().toLowerCase();
    const sel = body.selection ?? null;

    if (mode === 'chat-error') {
      return respond({ error: { code: 'service_unavailable', message: 'Chat fixture error' } }, 503);
    }

    const districtId = sel?.district_id || body.district_id || 'pilot-district-1';
    const dist = locations.districts.find(d => d.district_id === districtId) ?? locations.districts[0];
    const chicken = catalogues[dist.district_id]?.items.find(i => i.item_code === 1) ?? catalogues['pilot-district-1'].items[0];
    const basePrices = prices[dist.district_id] ?? prices['pilot-district-1'];

    if (mode === 'chat-offline') {
      return respond({
        kind: 'unavailable',
        reply_language: lang,
        reason: 'model_unavailable',
        answer: lang === 'ms'
          ? 'Model bahasa tempatan Tanya Bakul sedang luar talian. Berikut ialah petikan disahkan:'
          : 'The local Ask Bakul language model is currently offline. Here are the closest verified sections from Bakul Bijak documentation:',
        citations: [
          {
            id: 'S1',
            doc_id: 'price-comparisons-en',
            section_id: 'price-comparisons-en#seven-day-freshness-rule',
            title: 'Price comparisons and history',
            heading: 'Seven-day freshness rule',
            public_url: '/about-data#comparison-heading',
            excerpt: 'Only validated store observations recorded within seven calendar days inclusive enter fresh comparisons.',
            score: 12.4,
          },
        ],
        price_card: null,
        category_card: null,
        comparison_card: null,
        clarification: null,
        meta: { release_id: null, as_of: null, retrieval_method: 'bm25_fallback', model: 'qwen3:1.7b', latency_ms: 4.2 },
      });
    }

    if (/^(hi|hello|who are you)/.test(msg)) {
      return respond({
        kind: 'greeting',
        reply_language: lang,
        reason: null,
        answer: lang === 'ms'
          ? 'Hai! Saya Tanya Bakul, pembantu harga runcit Bakul Bijak.'
          : "Hi! I'm Ask Bakul, your Bakul Bijak grocery price assistant.",
        citations: [],
        price_card: null,
        category_card: null,
        comparison_card: null,
        clarification: null,
        meta: { release_id: null, as_of: null, retrieval_method: 'greeting_help', model: 'gemini-2.5-flash-lite', latency_ms: 1.0 },
      });
    }

    if (msg.includes('vegetables') || msg.includes('vegatables') || msg.includes('sayur')) {
      const catItems = catalogues[dist.district_id]?.items.slice(0, 10) ?? catalogues['pilot-district-1'].items.slice(0, 10);
      return respond({
        kind: 'category_list',
        reply_language: msg.includes('sayur') ? 'ms' : lang,
        reason: null,
        answer: msg.includes('sayur')
          ? `Senarai sayur-sayuran di ${dist.district} (${catItems.length} daripada ${catItems.length} barang ada rekod terkini).`
          : `Recorded vegetables in ${dist.district} (${catItems.length} of ${catItems.length} items with fresh prices).`,
        citations: [],
        price_card: null,
        category_card: {
          category_code: 'SAYUR-SAYURAN',
          category_en: 'Vegetables',
          district: { ...dist, is_state_area: false },
          release_id: status.release_id,
          as_of: status.as_of,
          max_age_days: 7,
          used_default_area: false,
          sort_mode: 'lowest',
          total_items: catItems.length,
          available_count: catItems.length,
          items: catItems.map((it) => ({
            item_code: it.item_code,
            item: it.item,
            en_name: englishNames.get(it.item_code)?.en ?? null,
            unit: it.unit,
            status: it.status,
            lowest_price: it.lowest_price,
            fresh_premise_count: it.fresh_premise_count,
            last_observed_on: addDays(status.as_of, -1),
            image: imageFor(it),
            item_url: `/items/${it.item_code}?district=${dist.district_id}`,
          })),
          browse_url: `/?district=${dist.district_id}&category=SAYUR-SAYURAN`,
        },
        comparison_card: null,
        clarification: null,
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_category_browser', model: 'gemini-2.5-flash-lite', latency_ms: 11.2 },
      });
    }

    if (msg.includes('compare') || msg.includes('banding')) {
      const jb = locations.districts[0];
      const kinta = locations.districts[1] ?? jb;
      return respond({
        kind: 'area_comparison',
        reply_language: msg.includes('banding') ? 'ms' : lang,
        reason: null,
        answer: msg.includes('banding')
          ? `Perbandingan antara kawasan bagi ${chicken.item} (${chicken.unit}).`
          : `Cross-area comparison for Standard chicken (${chicken.unit}) across ${jb.district} vs ${kinta.district}, ranked by lowest recorded price.`,
        citations: [],
        price_card: null,
        category_card: null,
        comparison_card: {
          item: {
            item_code: chicken.item_code,
            item: chicken.item,
            en_name: englishNames.get(chicken.item_code)?.en ?? 'Standard chicken',
            unit: chicken.unit,
            item_group: chicken.item_group,
            item_category: chicken.item_category,
            image: imageFor(chicken),
          },
          sort_mode: 'lowest',
          scope_label: `${jb.district} vs ${kinta.district}`,
          release_id: status.release_id,
          as_of: status.as_of,
          max_age_days: 7,
          best_district_id: kinta.district_id,
          rows: [
            {
              district: { ...kinta, is_state_area: false },
              status: 'available',
              price: '6.40',
              premise: 'TF VALUE MART TAMBUN',
              observed_on: addDays(status.as_of, -1),
              fresh_premise_count: 14,
              item_url: `/items/${chicken.item_code}?district=${kinta.district_id}`,
            },
            {
              district: { ...jb, is_state_area: false },
              status: 'available',
              price: '6.79',
              premise: 'MYDIN HYPERMARKET MUTIARA RINI',
              observed_on: addDays(status.as_of, -1),
              fresh_premise_count: 39,
              item_url: `/items/${chicken.item_code}?district=${jb.district_id}`,
            },
          ],
        },
        clarification: null,
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_area_comparator', model: 'gemini-2.5-flash-lite', latency_ms: 14.5 },
      });
    }

    if (msg.includes('apakah harga ayam')) {
      return respond({
        kind: 'clarification',
        reply_language: 'ms',
        reason: 'clarify_item',
        answer: 'Beberapa barang sepadan dengan carian tersebut. Pilih produk dan saiz pek yang tepat di bawah:',
        citations: [],
        price_card: null,
        category_card: null,
        comparison_card: null,
        clarification: {
          kind: 'clarify_item',
          resolved_item: null,
          resolved_district: { ...dist, is_state_area: false },
          item_candidates: [
            { item_code: 1, item: 'AYAM BERSIH - STANDARD', en_name: 'Standard chicken', unit: '1kg', item_group: 'BARANGAN SEGAR', item_category: 'AYAM' },
            { item_code: 2, item: 'AYAM BERSIH - SUPER', en_name: 'Super-grade chicken', unit: '1kg', item_group: 'BARANGAN SEGAR', item_category: 'AYAM' },
          ],
          location_candidates: [],
          browse_url: '/',
          sort_mode: 'lowest',
          category_query: null,
          compare_areas: [],
          scope_state: null,
        },
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_price_resolver', model: null, latency_ms: 5.0 },
      });
    }

    if (msg.includes('most expensive')) {
      return respond({
        kind: 'price_result',
        reply_language: lang,
        reason: null,
        answer: `Highest recorded price for Standard chicken (${chicken.unit}) in ${dist.district}.`,
        citations: [],
        price_card: {
          status: 'available',
          sort_mode: 'highest',
          release_id: status.release_id,
          as_of: status.as_of,
          max_age_days: 7,
          used_default_area: false,
          item: {
            item_code: chicken.item_code,
            item: chicken.item,
            en_name: englishNames.get(chicken.item_code)?.en ?? 'Standard chicken',
            unit: chicken.unit,
            item_group: chicken.item_group,
            item_category: chicken.item_category,
            image: imageFor(chicken),
          },
          district: { ...dist, is_state_area: false },
          lowest_price: '10.90',
          median_price: null,
          premise: 'PREMIUM GROCER JOHOR BAHRU',
          address: '10 Jalan Wong Ah Fook, Johor Bahru',
          premise_type: 'Pasar Raya',
          chain: null,
          observed_on: addDays(status.as_of, -1),
          age_days: 1,
          fresh_premise_count: basePrices.total,
          other_lowest_offers: [],
          has_older_history: false,
          latest_history_date: null,
          latest_history_median: null,
          history_observed_days: 0,
          item_url: `/items/${chicken.item_code}?district=${dist.district_id}`,
          history_url: `/items/${chicken.item_code}?district=${dist.district_id}#price-history`,
        },
        category_card: null,
        comparison_card: null,
        clarification: null,
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_price_resolver', model: 'gemini-2.5-flash-lite', latency_ms: 8.5 },
      });
    }

    if (msg.includes('predict') || msg.includes('next week') || msg.includes('ramalkan')) {
      return respond({
        kind: 'out_of_scope',
        reason: 'forecast_retired',
        answer: lang === 'ms'
          ? 'Bakul Bijak tidak meramal harga masa hadapan. Ramalan eksperimen telah ditamatkan.'
          : 'Bakul Bijak does not predict future prices. Experimental price forecasting was retired in favour of dated observed price comparisons.',
        citations: [],
        price_card: null,
        clarification: null,
        meta: { release_id: null, as_of: null, retrieval_method: null, model: null, latency_ms: 0.4 },
      });
    }

    if (msg.includes('stale') || mode === 'chat-stale') {
      return respond({
        kind: 'price_result',
        reason: null,
        answer: lang === 'ms'
          ? `Tiada rekod harga terkini dalam tempoh 7 hari bagi ${chicken.item} (${chicken.unit}) di ${dist.district}.`
          : `No recent recorded price within 7 days for Standard chicken (${chicken.unit}) in ${dist.district}.`,
        citations: [],
        price_card: {
          status: 'no_fresh_price',
          release_id: status.release_id,
          as_of: status.as_of,
          max_age_days: 7,
          used_default_area: false,
          item: {
            item_code: chicken.item_code,
            item: chicken.item,
            en_name: englishNames.get(chicken.item_code)?.en ?? 'Standard chicken',
            unit: chicken.unit,
            item_group: chicken.item_group,
            item_category: chicken.item_category,
            image: null,
          },
          district: { ...dist, is_state_area: false },
          lowest_price: null,
          premise: null,
          address: null,
          premise_type: null,
          chain: null,
          observed_on: null,
          age_days: null,
          fresh_premise_count: 0,
          other_lowest_offers: [],
          has_older_history: true,
          latest_history_date: '2026-11-05',
          latest_history_median: '9.450',
          history_observed_days: 12,
          item_url: `/items/${chicken.item_code}?district=${dist.district_id}`,
          history_url: `/items/${chicken.item_code}?district=${dist.district_id}#price-history`,
        },
        clarification: null,
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_price_resolver', model: null, latency_ms: 8.1 },
      });
    }

    if (sel?.item_code === 1 || msg.includes('standard chicken') || msg.includes('ayam bersih standard')) {
      const top = basePrices.prices[0];
      const runnerUp = basePrices.prices[1];
      return respond({
        kind: 'price_result',
        reason: null,
        answer: lang === 'ms'
          ? `Harga rekod terendah bagi ${chicken.item} (${chicken.unit}) di ${dist.district}.`
          : `Lowest recorded price for Standard chicken (${chicken.unit}) in ${dist.district}.`,
        citations: [],
        price_card: {
          status: 'available',
          release_id: status.release_id,
          as_of: status.as_of,
          max_age_days: 7,
          used_default_area: !msg.includes('johor') && !msg.includes('kinta') && !sel?.district_id && Boolean(body.district_id),
          item: {
            item_code: chicken.item_code,
            item: chicken.item,
            en_name: englishNames.get(chicken.item_code)?.en ?? 'Standard chicken',
            unit: chicken.unit,
            item_group: chicken.item_group,
            item_category: chicken.item_category,
            image: imageFor(chicken),
          },
          district: { ...dist, is_state_area: false },
          lowest_price: top.price,
          premise: 'MYDIN HYPERMARKET MUTIARA RINI WITH A LONG SOURCE STORE NAME',
          address: 'Jalan Jasa 1, Taman Mutiara Rini, 81300 Skudai, Johor Darul Ta\'zim',
          premise_type: top.premise_type,
          chain: fixtureChain('mydin'),
          observed_on: addDays(status.as_of, -1),
          age_days: 1,
          fresh_premise_count: basePrices.total,
          other_lowest_offers: runnerUp ? [{
            premise_code: runnerUp.premise_code,
            premise: runnerUp.premise,
            address: runnerUp.address,
            premise_type: runnerUp.premise_type,
            price: runnerUp.price,
            observed_on: addDays(status.as_of, -1),
            age_days: 1,
            chain: null,
          }] : [],
          has_older_history: false,
          latest_history_date: null,
          latest_history_median: null,
          history_observed_days: 0,
          item_url: `/items/${chicken.item_code}?district=${dist.district_id}`,
          history_url: `/items/${chicken.item_code}?district=${dist.district_id}#price-history`,
        },
        clarification: null,
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_price_resolver', model: null, latency_ms: 9.5 },
      });
    }

    if (msg.includes('eggs') || msg.includes('harga ayam')) {
      return respond({
        kind: 'clarification',
        reason: 'clarify_item',
        answer: lang === 'ms'
          ? 'Beberapa barang sepadan dengan carian tersebut. Pilih produk dan saiz pek yang tepat di bawah:'
          : 'Multiple exact items match that request. Choose the exact product and pack size below:',
        citations: [],
        price_card: null,
        clarification: {
          kind: 'clarify_item',
          resolved_item: null,
          resolved_district: { ...dist, is_state_area: false },
          item_candidates: [
            { item_code: 1, item: 'AYAM BERSIH - STANDARD', en_name: 'Standard chicken', unit: '1kg', item_group: 'BARANGAN SEGAR', item_category: 'AYAM' },
            { item_code: 2, item: 'AYAM BERSIH - SUPER', en_name: 'Super-grade chicken', unit: '1kg', item_group: 'BARANGAN SEGAR', item_category: 'AYAM' },
          ],
          location_candidates: [],
          browse_url: '/',
        },
        meta: { release_id: status.release_id, as_of: status.as_of, retrieval_method: 'deterministic_price_resolver', model: null, latency_ms: 6.0 },
      });
    }

    return respond({
      kind: 'cited_answer',
      reason: null,
      answer: lang === 'ms'
        ? 'Perbandingan harga terkini menggunakan tarikh kalendar Malaysia dan hanya menerima rekod dalam tempoh tujuh hari kalendar [S1]. Harga yang tiada kekal tidak diketahui dan tidak pernah dijadikan RM0 [S2].'
        : 'Current comparisons use the Malaysian calendar date and include observations within seven calendar days inclusive [S1]. Missing store prices remain unknown and never become RM0 [S2].',
      citations: [
        {
          id: 'S1',
          doc_id: 'price-comparisons-en',
          section_id: 'price-comparisons-en#seven-day-freshness-rule',
          title: 'Price comparisons and history',
          heading: 'Seven-day freshness rule',
          public_url: '/about-data#comparison-heading',
          excerpt: 'Only validated store observations recorded within seven calendar days inclusive enter fresh comparisons.',
          score: 0.991,
        },
        {
          id: 'S2',
          doc_id: 'price-comparisons-en',
          section_id: 'price-comparisons-en#missing-prices',
          title: 'Price comparisons and history',
          heading: 'Missing prices and stale observations',
          public_url: '/about-data#comparison-heading',
          excerpt: 'Missing prices remain unknown and are never replaced with RM0.',
          score: 0.924,
        },
      ],
      price_card: null,
      clarification: null,
      meta: { release_id: null, as_of: null, retrieval_method: 'hybrid_rerank', model: 'qwen3:1.7b', latency_ms: 1420.5 },
    });
  }
  if (url.pathname.endsWith('/locations')) return respond(mode.startsWith('nearby') ? {...locations, as_of: today()} : mode === 'stale' || mode === 'methodology-stale' ?
    { ...locations, as_of: '2026-11-20' } : locations);
  const district = url.searchParams.get('district') || 'pilot-district-1';
  if (!prices[district]) return respond({ error: { code: 'unknown_district' } }, 404);
  if (url.pathname === '/api/v1/items') {
    const base = catalogues[district];
    const q = (url.searchParams.get('q') || '').trim().toLowerCase();
    const category = url.searchParams.get('category');
    const asOf = url.searchParams.get('as_of') || status.as_of;
    const unavailable = ['stale', 'empty', 'nearby-stale', 'methodology-stale'].includes(mode);
    const matches = base.items.filter((item) => {
      const alias = englishNames.get(item.item_code);
      const english = alias?.item === item.item && alias.unit === item.unit ? alias.en : '';
      return (!q || item.item.toLowerCase().includes(q) || english.toLowerCase().includes(q) ||
        String(item.item_code).includes(q)) && (!category || item.item_category === category);
    });
    const after = Number(url.searchParams.get('cursor') || 0);
    const limit = mode === 'paged' ? 2 : 25;
    const categories = base.categories.map((entry) => ({ ...entry,
      item_group: base.items.find((item) => item.item_category === entry.category)?.item_group,
    }));
    return respond({ ...base, q, category, as_of: asOf, total: matches.length, limit,
      categories,
      next_cursor: matches.length > after + limit ? String(after + limit) : null,
      items: matches.slice(after, after + limit).map((item) => ({ ...item, image: imageFor(item), quantity_rule: quantityRule(item),
        status: unavailable ? 'unavailable' : item.status,
        lowest_price: unavailable ? null : item.lowest_price,
        fresh_premise_count: unavailable ? 0 : item.fresh_premise_count,
        last_observed_on: unavailable ? (mode === 'methodology-stale' ? addDays(today(), -9) : '2026-11-11') : addDays(asOf, -1),
      })) });
  }
  const code = Number(url.pathname.match(/\/items\/(\d+)/)?.[1] || '1');
  const sourceIdentity = catalogues[district].items.find((item) => item.item_code === code);
  if (!sourceIdentity) return respond({ error: { code: 'unknown_item' } }, 404);
  const identity = { ...sourceIdentity, image: imageFor(sourceIdentity), quantity_rule: quantityRule(sourceIdentity) };
  if (url.pathname.endsWith('/prices')) {
    if (mode === 'partial') return respond({ error: { code: 'database_unavailable' } }, 503);
    const asOf = url.searchParams.get('as_of') ?? status.as_of;
    const base = prices[district];
    const unavailable = ['stale', 'empty'].includes(mode);
    const sourceRows=mode.startsWith('brands-remaining')?
      Array.from({length:10},(_,index)=>({...base.prices[index%base.prices.length],premise_code:90000+index,
        price:(6.79+index/10).toFixed(2)})):base.prices;
    // Test dates are synthetic. Values/premise labels originate in saved public examples.
    return respond({ ...base, item: identity, as_of: asOf, status: unavailable ? 'unavailable' : 'available',
      total: unavailable ? 0 : mode.startsWith('brands-remaining')?sourceRows.length:base.total, reason: unavailable ? 'no_fresh_observations' : null,
      prices: unavailable ? [] : sourceRows.map((row,index) => ({
        ...row, observed_on: addDays(asOf, -1), age_days: 1,chain:null,
        ...(mode.startsWith('brands')?brandScenario(index):{}),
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
