# Bakul Bijak

Bakul Bijak is a Malaysian grocery price comparison app built on KPDN and DOSM’s
PriceCatcher data. Browse products in Bahasa Melayu or English, compare recorded
prices by district or state, and estimate a shopping basket before you go.

- **Compare prices** using the exact product, pack size and observation date
  (up to seven calendar days old by default).
- **Build a basket** and see which stores cover every item. Partial estimates
  show the missing items. Nearby comparisons use available store coordinates.
- **Explore price history** with daily medians and store coverage. Forecasting
  is evaluated offline, and the app shows evaluation status and results.
- **Ask Bakul** in Bahasa Melayu or English for recorded item prices, state and
  district comparisons, or how Bakul Bijak handles freshness, baskets and data.

## Screenshots

| Browse & compare | Shopping basket | Ask Bakul |
| :---: | :---: | :---: |
| ![Bakul Bijak Browse section](.github/assets/browse.png) | ![Bakul Bijak Basket comparison](.github/assets/basket.png) | ![Bakul Bijak Ask Bakul chat](.github/assets/ask-bakul.png) |

## How it works

The Python pipelines download and validate PriceCatcher snapshots, then publish
versioned releases to PostgreSQL. FastAPI serves release-scoped data, and the
SvelteKit frontend presents it in a mobile-friendly shop and basket interface.

| Directory | Contents |
| --- | --- |
| `apps/web` | SvelteKit interface, charts and browser tests |
| `services/api` | FastAPI routes and response schemas |
| `packages/bakul_bijak` | Price, basket and release logic |
| `pipelines` | Source acquisition, publication and forecasting |
| `configs` | Item, store, media and evaluation settings |

## Run locally

You’ll need Python 3.12, `uv`, PostgreSQL 18, Node 24 and pnpm 10.34.9. Run
commands from the repository root. Copy [`.env.example`](.env.example) to
`.env` and set `BAKUL_BIJAK_DATABASE_URL` for an empty local database. On Windows,
`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/local_postgres.ps1 start`
starts the project’s local PostgreSQL instance using the example settings.

**Terminal 1 · Load the pilot and start FastAPI**

```sh
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m pipelines.refresh
uv run --locked uvicorn services.api.app:app --host 127.0.0.1 --port 8000
```

The refresh downloads current-month source data and publishes the 25-item pilot
for Johor Bahru and Kinta. For an existing release, start the API directly. To use
an existing nationwide release, set `BAKUL_BIJAK_DATABASE_URL` to its database.

**Terminal 2 · Start the website**

```sh
pnpm install --frozen-lockfile
pnpm dev
```

Open [Bakul Bijak](http://127.0.0.1:5173/) and the [interactive API](http://127.0.0.1:8000/docs).
If the API uses another address, set `BAKUL_BIJAK_API_ORIGIN` before starting the
website. The API exposes its status at `/api/v1/health/ready`.

### Existing installations

- Existing configuration can still use the previous `BAKUL_*` variable names
  where a `BAKUL_BIJAK_*` spelling is documented. Python callers can continue
  importing `bakul_core` while they move to `bakul_bijak`.
- The frozen November 2026 shadow evaluation pins the original
  `bakul_core.config` module and its feature preparation files by hash. The
  low-level `python -m pipelines.ingest` command still reads `BAKUL_*`
  settings. The normal `pipelines.refresh` command accepts both spellings.
- The PostgreSQL role and database `bakul`, `bakul_nationwide_staging` database,
  `bakul_restore_*` restore targets and installed `Bakul-*` Windows tasks keep
  the names used by the local setup and recovery scripts.
- Browsers continue using `bakul.basket.v1` for saved baskets and `bakul-language`
  for language preferences on the same site. API clients continue using `/api/v1`.

## Development checks

```sh
uv run --locked --group forecasting pytest
pnpm check
pnpm test
pnpm test:e2e
```

Database integration tests use `BAKUL_BIJAK_TEST_DATABASE_URL` for a disposable
PostgreSQL database. The browser tests use local fixtures and require Chrome.
The [OpenAPI contract](docs/api/openapi.json) describes the read API.

## Data and credits

Bakul Bijak is an independent project. Prices are dated observations, and
availability and shelf prices can change. The [data methodology](docs/DATA_COVERAGE_REPORT.md)
explains freshness, missing observations and basket coverage.

[PriceCatcher data](https://data.gov.my/data-catalogue/pricecatcher) is provided by
KPDN and DOSM under CC BY 4.0. Product and store artwork have separate source
terms recorded in the [media notices](apps/web/static/media/NOTICE.md) and
[asset manifests](configs/).
