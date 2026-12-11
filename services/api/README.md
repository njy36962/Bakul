# Bakul Bijak read API

FastAPI serves catalogue items, dated price histories, state and district store
comparisons, store locations, basket estimates, data status, offline model
performance and the Ask Bakul chat endpoint (`/api/v1/chat`). Responses pin one
published price release so a shopping journey can use consistent data across
requests.

Follow the [project quick start](../../README.md#run-locally) to publish a release
and start the API. The server exposes interactive documentation at `/docs`.
The [OpenAPI contract](../../docs/api/openapi.json) lists the request and response
schemas.
