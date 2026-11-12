import { BAKUL_API_ORIGIN } from '$app/env/private';
import { loadItemScreen } from '#lib/server/item-data.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, url, params, setHeaders }) => {
  setHeaders({ 'cache-control': 'no-store' });
  return loadItemScreen(fetch, BAKUL_API_ORIGIN, url, params.itemCode);
};
