import { BAKUL_API_ORIGIN } from '$app/env/private';
import { json } from '@sveltejs/kit';
import { z } from 'zod';
import { storeLocationsSchema } from '#lib/contracts.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({url, fetch}) => {
  const headers = {'cache-control': 'no-store'};
  const fail = (message: string, status = 503) => json({error: {message}}, {status, headers});
  const district = url.searchParams.get('district') ?? '';
  const release = url.searchParams.get('release_id') ?? '';
  if (!/^[a-zA-Z0-9-]{1,80}$/.test(district) || !z.uuid().safeParse(release).success ||
      [...url.searchParams.keys()].some((key) => !['district', 'release_id'].includes(key)))
    return fail('Choose a valid district and data release.', 422);
  try {
    const target = new URL('/api/v1/store-locations', BAKUL_API_ORIGIN);
    target.searchParams.set('district', district);
    target.searchParams.set('release_id', release);
    const response = await fetch(target, {headers: {accept: 'application/json'}, signal: AbortSignal.timeout(10_000)});
    if (!response.ok) return fail('Reviewed store locations could not be loaded. Try again or use your device location.');
    const result = storeLocationsSchema.parse(await response.json());
    if (result.release_id !== release || result.district.district_id !== district) throw new Error('Location context mismatch');
    return json(result, {headers});
  } catch { return fail('Reviewed store locations could not be loaded. Try again or use your device location.'); }
};
