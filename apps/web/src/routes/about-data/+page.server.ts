import {BAKUL_API_ORIGIN} from '$app/env/private';
import {loadMethodology} from '#lib/server/methodology-data.ts';
import type {PageServerLoad} from './$types';
export const load: PageServerLoad = ({fetch, url, setHeaders}) => {
  setHeaders({'cache-control': 'no-store'});
  return loadMethodology(fetch, BAKUL_API_ORIGIN, url);
};
