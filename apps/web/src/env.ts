import { defineEnvVars } from '@sveltejs/kit/env';

export const variables = defineEnvVars({
  BAKUL_API_ORIGIN: {
    schema: (value: string | undefined) => {
      const url = new URL(value ?? 'http://127.0.0.1:8000');
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
        throw new Error('BAKUL_API_ORIGIN must be an HTTP origin without credentials');
      }
      return url.origin;
    },
  },
});
