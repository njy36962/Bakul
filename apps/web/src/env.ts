import { defineEnvVars } from '@sveltejs/kit/env';

// The server validates the selected origin after resolving the legacy alias.
const optionalOrigin = { schema: (value: string | undefined) => value };

export const variables = defineEnvVars({
  BAKUL_BIJAK_API_ORIGIN: optionalOrigin,
  BAKUL_API_ORIGIN: optionalOrigin,
});
