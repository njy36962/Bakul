import { BAKUL_API_ORIGIN } from '$app/env/private';
import { json } from '@sveltejs/kit';
import { basketRequestSchema, basketComparisonSchema } from '#lib/contracts.ts';
import { validateNearbyEcho } from '#lib/server/nearby-validation.ts';
import type { RequestHandler } from './$types';

export const POST: RequestHandler = async ({request, fetch, url}) => {
  const fail = (message: string, status = 422) => json({error: {message}}, {status, headers: {'cache-control': 'no-store'}});
  if (request.headers.get('origin') && request.headers.get('origin') !== url.origin) return fail('Open your basket on this site to compare.', 403);
  if (!request.headers.get('content-type')?.startsWith('application/json')) return fail('Send a JSON basket.');
  let body;
  try {
    const reader = request.body?.getReader();
    if (!reader) return fail('Your basket is empty.');
    const chunks: Uint8Array[] = [];
    let size = 0;
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.length;
      if (size > 150_000) { await reader.cancel(); return fail('This basket is too large.'); }
      chunks.push(value);
    }
    const bytes = new Uint8Array(size); let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
    body = basketRequestSchema.parse(JSON.parse(new TextDecoder().decode(bytes)));
  } catch { return fail('Check your basket quantities and comparison date.'); }
  try {
    const response = await fetch(new URL('/api/v1/basket/compare', BAKUL_API_ORIGIN), {
      method: 'POST', headers: {'content-type': 'application/json', accept: 'application/json'},
      body: JSON.stringify(body), signal: AbortSignal.timeout(10_000),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      return fail([404, 422].includes(response.status) && typeof error?.error?.message === 'string' ?
        error.error.message : 'Recorded prices could not be loaded. Please try again.',
      [404, 422].includes(response.status) ? response.status : 503);
    }
    const result = basketComparisonSchema.parse(await response.json());
    validateNearbyEcho(body.nearby, result);
    if (result.release_id !== body.release_id || result.as_of !== body.as_of ||
        result.district.district_id !== body.district) throw new Error('Context mismatch');
    const requested = new Map<number, {quantity: number; item: string; unit: string}>();
    for (const line of body.items) {
      const previous = requested.get(line.item_code);
      if (previous && (previous.item !== line.expected_item || previous.unit !== line.expected_unit))
        throw new Error('Conflicting saved identities');
      requested.set(line.item_code, {quantity: (previous?.quantity ?? 0) + Math.round(Number(line.quantity) * 100),
        item: line.expected_item, unit: line.expected_unit});
    }
    if (requested.size !== result.items.length || result.items.some(line => {
      const expected = requested.get(line.item.item_code);
      return !expected || expected.item !== line.item.item || expected.unit !== line.item.unit ||
        expected.quantity !== Math.round(Number(line.quantity) * 100);
    })) throw new Error('Basket response identity mismatch');
    return json(result, {headers: {'cache-control': 'no-store'}});
  } catch { return fail('Recorded prices could not be loaded. Please try again.', 503); }
};
