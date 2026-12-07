import { apiOrigin } from '#lib/api-origin.server.ts';
import { loadItemScreen } from '#lib/server/item-data.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, url, params, setHeaders }) => {
  setHeaders({ 'cache-control': 'no-store' });
  return loadItemScreen(fetch, apiOrigin, url, params.itemCode);
};
