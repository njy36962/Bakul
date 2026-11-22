import json
from pathlib import Path

from services.api.app import create_app


def test_checked_in_contract_matches_routes_and_money_response_types():
    schema = create_app().openapi()
    assert schema == json.loads(Path("docs/api/openapi.json").read_text(encoding="utf-8"))
    assert set(schema["paths"]) == {
        "/api/v1/data-status",
        "/api/v1/model-performance",
        "/api/v1/locations",
        "/api/v1/store-locations",
        "/api/v1/basket/items",
        "/api/v1/basket/compare",
        "/api/v1/items",
        "/api/v1/items/{item_code}",
        "/api/v1/items/{item_code}/history",
        "/api/v1/items/{item_code}/forecast",
        "/api/v1/items/{item_code}/prices",
        "/api/v1/health/live",
        "/api/v1/health/ready",
    }
    for path in ["/api/v1/items/{item_code}/history", "/api/v1/items/{item_code}/prices"]:
        assert (
            schema["paths"][path]["get"]["responses"]["422"]["content"]["application/json"][
                "schema"
            ]["$ref"]
            == "#/components/schemas/ErrorResponse"
        )
    assert schema["components"]["schemas"]["StorePrice"]["properties"]["price"]["type"] == "string"
