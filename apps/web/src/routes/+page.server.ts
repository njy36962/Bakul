import { apiOrigin } from '#lib/api-origin.server.ts';
import { loadCatalogue } from '#lib/server/catalogue-data.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = ({ fetch, url, setHeaders }) => {
  setHeaders({ 'cache-control': 'no-store' });
  return loadCatalogue(fetch, apiOrigin, url);
};
