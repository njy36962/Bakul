import { BAKUL_API_ORIGIN } from '$app/env/private';
import { json } from '@sveltejs/kit';
import { z } from 'zod';
import { basketItemsSchema } from '#lib/contracts.ts';
import type { RequestHandler } from './$types';

const itemCode = z.string().regex(/^[1-9]\d*$/).transform(Number).pipe(z.int().positive());
const itemCodes = z.array(itemCode).min(1).max(50);

export const GET: RequestHandler = async ({ url, fetch, request }) => {
  const headers = { 'cache-control': 'no-store' };
  const release = url.searchParams.get('release_id')?.toLowerCase();
  const codes = itemCodes.safeParse(url.searchParams.getAll('item_code'));
  if (!z.uuid().safeParse(release).success || !release || !codes.success ||
      url.searchParams.getAll('release_id').length !== 1 ||
      [...url.searchParams.keys()].some(key => key !== 'release_id' && key !== 'item_code')) {
    return json({ error: { message: 'Choose valid saved item codes and a data release.' } }, { status: 422, headers });
  }

  try {
    const target = new URL('/api/v1/basket/items', BAKUL_API_ORIGIN);
    const expected = new Set(codes.data);
    target.searchParams.set('release_id', release);
    for (const code of expected) target.searchParams.append('item_code', String(code));
    const response = await fetch(target, {
      headers: { accept: 'application/json' },
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(5000)]),
    });
    if (!response.ok) throw new Error('Upstream lookup failed');
    const result = basketItemsSchema.parse(await response.json());
    if (result.release_id !== release || result.items.some(item => !expected.delete(item.item_code))) {
      throw new Error('Unexpected lookup context');
    }
    return json(result, { headers });
  } catch {
    return json({ error: { message: 'Saved items could not be checked. Please try again.' } }, { status: 503, headers });
  }
};
