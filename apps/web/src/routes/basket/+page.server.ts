import { BAKUL_API_ORIGIN } from '$app/env/private';
import { loadCatalogue } from '#lib/server/catalogue-data.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = ({fetch, url, setHeaders}) => {
  setHeaders({'cache-control': 'no-store'});
  const context = new URL(url);
  for (const field of ['q', 'category', 'cursor']) context.searchParams.delete(field);
  return loadCatalogue(fetch, BAKUL_API_ORIGIN, context, {includeItems: false});
};
