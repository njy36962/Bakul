import { BAKUL_API_ORIGIN, BAKUL_BIJAK_API_ORIGIN } from '$app/env/private';

const url = URL.parse(BAKUL_BIJAK_API_ORIGIN ?? BAKUL_API_ORIGIN ?? 'http://127.0.0.1:8000');
if (!url || !['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
  throw new Error('BAKUL_BIJAK_API_ORIGIN must be an HTTP origin without credentials');
}

export const apiOrigin = url.origin;
