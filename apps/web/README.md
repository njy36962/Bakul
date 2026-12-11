# Bakul Bijak web application

The SvelteKit frontend serves the catalogue, state and district price
comparisons, price histories, shopping basket, data methodology and Ask Bakul
chat. It reads FastAPI from the server using `BAKUL_BIJAK_API_ORIGIN`, which
defaults to `http://127.0.0.1:8000`. Existing deployments can still use
`BAKUL_API_ORIGIN`.

Follow the [project quick start](../../README.md#run-locally) to load data and
start both services. From the repository root, `pnpm check` checks types,
`pnpm test` runs unit tests, and `pnpm test:e2e` runs Chrome against the fixture API.

The [style guide](STYLE_GUIDE.md) documents the Anyam logo files and the shared
typography, colour, icon and motion tokens.
