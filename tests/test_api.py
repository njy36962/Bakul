from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from bakul_bijak.price_service import PriceService
from bakul_bijak.publication import publish_release
from bakul_bijak.repository import PriceRepository
from pipelines.ingest import build_release
from services.api.app import create_app


@pytest.fixture
def api(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    path = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, path, settings)
    app = create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 16))
    with TestClient(app) as client:
        yield client, path, settings, postgres_engine


def test_exact_item_prices_use_latest_at_request_date_not_future_rows(api):
    client, path, _, _ = api
    r = client.get(
        "/api/v1/items/1/prices", params={"district": "pilot-district-1", "as_of": "2026-10-01"}
    )
    assert r.status_code == 200
    data = r.json()
    assert data["release_id"] == path.name
    assert data["as_of"] == "2026-10-01"
    assert data["item"]["unit"] == "1kg"
    assert data["prices"][0]["observed_on"] == "2026-10-01"
    assert data["prices"][0]["price"] == "10.00"
    assert (
        client.get(
            "/api/v1/items/1/prices", params={"district": "pilot-district-1", "as_of": "2026-10-02"}
        ).json()["prices"][0]["price"]
        == "11.00"
    )
    assert r.headers["x-request-id"]


def test_basket_api_latest_freshness_release_and_input_boundaries(api):
    client, path, _, _ = api
    body = {
        "district": "pilot-district-1",
        "as_of": "2026-10-02",
        "release_id": path.name,
        "items": [
            {"item_code": 1, "quantity": "2", "expected_item": "Chicken", "expected_unit": "1kg"}
        ],
    }
    response = client.post("/api/v1/basket/compare", json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["release_id"] == path.name and data["as_of"] == "2026-10-02"
    assert data["complete_stores"][0]["total"] == "22.00"
    assert data["complete_stores"][0]["lines"][0]["observed_on"] == "2026-10-02"
    # Latest on Oct 8 is usable through Oct 15; Oct 16 is unknown, not zero.
    inclusive = client.post("/api/v1/basket/compare", json={**body, "as_of": "2026-10-15"}).json()
    assert inclusive["complete_stores"][0]["lines"][0]["age_days"] == 7
    stale = client.post("/api/v1/basket/compare", json={**body, "as_of": "2026-10-16"}).json()
    assert stale["status"] == "unavailable" and stale["multi_store"]["total"] is None
    assert stale["unavailable_count"] == 1
    for patch in [
        {"as_of": "2026-10-17"},
        {"items": []},
        {"items": [{"item_code": 1, "quantity": 2}]},
        {"items": [{"item_code": True, "quantity": "1"}]},
        {"items": [{"item_code": 1, "quantity": "0.5"}]},
        {"items": [{"item_code": 1, "quantity": "1", "expected_unit": "5kg"}]},
    ]:
        assert client.post("/api/v1/basket/compare", json={**body, **patch}).status_code == 422
    for patch in [
        {"district": "missing"},
        {"release_id": "00000000-0000-0000-0000-000000000001"},
        {"items": [{"item_code": 999, "quantity": "1"}]},
    ]:
        assert client.post("/api/v1/basket/compare", json={**body, **patch}).status_code == 404


def test_basket_items_resolve_exact_codes_on_the_requested_release(api, release_fixture):
    from sqlalchemy import insert

    from bakul_bijak.database import items

    client, first, settings, engine = api
    with engine.begin() as connection:
        connection.execute(
            insert(items),
            [
                {
                    "release_id": first.name,
                    "item_code": code,
                    "item": f"Exact item {code}",
                    "unit": "1kg",
                    "item_group": "Group",
                    "item_category": "Category",
                }
                for code in range(2000, 2030)
            ],
        )
    _, bundle = release_fixture
    revised = build_release([bundle(revised_price=12)], settings, as_of=date(2026, 11, 12))
    publish_release(engine, revised, settings)
    endpoint = "/api/v1/basket/items"
    params = {"release_id": first.name, "item_code": [2029, 1, 9999, 2029]}
    response = client.get(endpoint, params=params)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["release_id"] == first.name
    assert [(item["item_code"], item["item"], item["unit"]) for item in body["items"]] == [
        (1, "Chicken", "1kg"),
        (2029, "Exact item 2029", "1kg"),
    ]
    assert body["items"][1]["quantity_rule"]["step"] == "1"
    latest = client.get(endpoint, params={**params, "release_id": revised.name}).json()
    assert [item["item_code"] for item in latest["items"]] == [1]
    for codes in ([], [0], [9007199254740992], list(range(1, 52))):
        assert client.get(endpoint, params={**params, "item_code": codes}).status_code == 422
    assert client.get(endpoint, params={**params, "release_id": "bad"}).status_code == 422
    assert (
        client.get(
            endpoint, params={**params, "release_id": "00000000-0000-0000-0000-000000000001"}
        ).status_code
        == 404
    )


def test_basket_api_complete_partial_multi_and_future_rows_share_snapshot(api):
    from sqlalchemy import insert, select

    from bakul_bijak.database import items, observations, premises

    client, path, _, engine = api
    with engine.begin() as connection:
        snapshot = connection.execute(select(observations.c.snapshot_id).limit(1)).scalar_one()
        connection.execute(
            insert(items),
            [
                {
                    "release_id": path.name,
                    "item_code": 2,
                    "item": "Eggs",
                    "unit": "30 biji",
                    "item_group": "Fresh",
                    "item_category": "Eggs",
                }
            ],
        )
        connection.execute(
            insert(premises),
            [
                {
                    "release_id": path.name,
                    "premise_code": code,
                    "premise": f"Store {code}",
                    "district_id": "pilot-district-1",
                }
                for code in (3, 4, 5)
            ],
        )
        connection.execute(
            insert(observations),
            [
                {
                    "release_id": path.name,
                    "snapshot_id": snapshot,
                    "item_code": item,
                    "premise_code": store,
                    "date": date(2026, 10, day),
                    "price": Decimal(price),
                }
                for item, store, day, price in [
                    (2, 1, 8, "9.00"),
                    (2, 3, 8, "4.00"),
                    (1, 4, 8, "8.00"),
                    (2, 4, 8, "8.00"),
                    (1, 5, 12, "0.01"),
                    (2, 5, 3, "0.01"),
                    (2, 2, 8, "0.01"),  # Different district cannot enter this basket.
                ]
            ],
        )
    body = {
        "district": "pilot-district-1",
        "as_of": "2026-10-11",
        "items": [{"item_code": 1, "quantity": "1"}, {"item_code": 2, "quantity": "1"}],
    }
    response = client.post("/api/v1/basket/compare", json=body)
    assert response.status_code == 200
    data = response.json()
    assert [store["premise_code"] for store in data["complete_stores"]] == [4, 1]
    assert [store["total"] for store in data["complete_stores"]] == ["16.00", "19.00"]
    assert data["partial_count"] == 1 and data["unavailable_count"] == 1
    assert data["partial_stores"][0]["missing_item_codes"] == [1]
    assert data["partial_stores"][0]["total"] is None
    assert data["multi_store"]["total"] == "12.00" and data["multi_store"]["store_count"] == 2
    assert {line["observed_on"] for line in data["multi_store"]["lines"]} == {"2026-10-08"}


def test_freshness_boundary_and_default_today_do_not_make_stale_data_recent(api):
    client, _, _, _ = api
    base = {"district": "pilot-district-2"}
    inclusive = client.get("/api/v1/items/1/prices", params={**base, "as_of": "2026-10-15"}).json()
    assert inclusive["prices"][0]["age_days"] == 7
    stale = client.get("/api/v1/items/1/prices", params=base).json()
    assert stale["as_of"] == "2026-10-16"
    assert stale["status"] == "unavailable"
    assert stale["reason"] == "no_fresh_observations"
    assert stale["prices"] == [] and stale["total"] == 0
    same_day = client.get(
        "/api/v1/items/1/prices", params={**base, "as_of": "2026-10-08", "max_age_days": 0}
    ).json()
    assert same_day["prices"][0]["age_days"] == 0


def test_history_exposes_calendar_gaps_as_nulls_with_counts(api):
    client, path, _, _ = api
    r = client.get(
        "/api/v1/items/1/history",
        params={"district": "pilot-district-2", "start": "2026-10-01", "end": "2026-10-12"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["release_id"] == path.name and data["series_kind"] == "observed_median"
    assert data["observed_days"] == 8 and data["missing_days"] == 4
    assert data["points"][1] == {"date": "2026-10-02", "median_price": "11.000", "premise_count": 1}
    assert data["points"][8] == {"date": "2026-10-09", "median_price": None, "premise_count": 0}


def test_valid_history_with_no_observations_is_typed_unavailable(api):
    client, _, _, _ = api
    r = client.get(
        "/api/v1/items/1/history",
        params={"district": "pilot-district-1", "start": "2026-09-01", "end": "2026-09-02"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "unavailable"
    assert r.json()["points"][0]["median_price"] is None


@pytest.mark.parametrize(
    "endpoint,params",
    [
        ("prices", {"as_of": "2026-10-17"}),
        ("prices", {"max_age_days": 8}),
        ("prices", {"limit": 101}),
        ("prices", {"offset": -1}),
        ("history", {"start": "2026-10-12", "end": "2026-10-01"}),
        ("history", {"start": "2024-01-01", "end": "2026-10-01"}),
        ("history", {"end": "2026-10-17"}),
        ("history", {"series_kind": "panel_median"}),
    ],
)
def test_invalid_inputs_are_422(api, endpoint, params):
    client, _, _, _ = api
    r = client.get(f"/api/v1/items/1/{endpoint}", params={"district": "pilot-district-1", **params})
    assert r.status_code == 422
    assert set(r.json()["error"]) == {"code", "message"}


def test_unknown_item_district_and_release_are_404(api):
    client, _, _, _ = api
    assert (
        client.get("/api/v1/items/999/prices", params={"district": "pilot-district-1"}).status_code
        == 404
    )
    assert client.get("/api/v1/items/1/prices", params={"district": "unknown"}).status_code == 404
    assert (
        client.get(
            "/api/v1/items/1/prices",
            params={
                "district": "pilot-district-1",
                "release_id": "00000000-0000-0000-0000-000000000000",
            },
        ).status_code
        == 404
    )


def test_pagination_keeps_total_and_release_context(api):
    client, path, _, _ = api
    r = client.get(
        "/api/v1/items/1/prices",
        params={
            "district": "pilot-district-1",
            "as_of": "2026-10-08",
            "limit": 1,
            "offset": 1,
            "release_id": path.name,
        },
    )
    assert r.status_code == 200 and r.json()["prices"] == []
    assert r.json()["total"] == 1 and r.json()["release_id"] == path.name


def test_empty_database_returns_503_without_breaking_liveness(postgres_engine):
    with TestClient(create_app(engine=postgres_engine)) as client:
        assert client.get("/api/v1/health/live").status_code == 200
        assert client.get("/api/v1/health/ready").status_code == 503
        r = client.get("/api/v1/data-status")
        assert r.status_code == 503 and r.json()["error"]["code"] == "dataset_unavailable"


def test_database_failure_returns_safe_503_and_liveness_stays_available():
    from bakul_bijak.config import Settings

    settings = Settings(database_url="postgresql+psycopg://invalid:invalid@127.0.0.1:1/invalid")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health/live").status_code == 200
        result = client.get("/api/v1/data-status")
        assert result.status_code == 503
        assert "invalid" not in result.text


def test_status_keeps_source_freshness_separate_from_job_time(api):
    client, path, _, _ = api
    result = client.get("/api/v1/data-status").json()
    assert result["status"] == "stale" and result["source_age_days"] == 8
    assert result["max_observed_on"] == "2026-10-08"
    assert result["forecast_enabled"] is False
    assert result["last_attempt"]["status"] == "succeeded"
    assert all("storage_path" not in source for source in result["sources"])
    slim = client.get("/api/v1/data-status", params={"include_daily": "false"}).json()
    assert slim["release_id"] == result["release_id"]
    assert slim["status"] == result["status"]
    assert slim["max_observed_on"] == result["max_observed_on"]
    assert len(slim["districts"]) == len(result["districts"])
    assert all(d["daily_coverage"] == [] and d["missing_dates"] == [] for d in slim["districts"])
    assert client.get("/api/v1/health/ready").json()["release_id"] == path.name


def test_repeated_read_stays_on_pinned_release_while_new_release_publishes(api, release_fixture):
    _, first, settings, engine = api
    _, bundle = release_fixture
    revised = build_release([bundle(revised_price=12)], settings, as_of=date(2026, 11, 12))
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as c:
        with c.begin():
            c.execute(text("SET TRANSACTION READ ONLY"))
            service = PriceService(PriceRepository(c), settings, today=lambda: date(2026, 10, 12))
            assert service.release()["id"] == first.name
            publish_release(engine, revised, settings)
            assert service.release()["id"] == first.name
    with engine.connect() as c:
        assert PriceRepository(c).release()["id"] == revised.name
        old = PriceService(PriceRepository(c), settings, today=lambda: date(2026, 10, 12)).prices(
            1, "pilot-district-1", as_of=date(2026, 10, 2), release_id=first.name
        )
        assert old["prices"][0]["price"] == Decimal("11.00")


def test_request_connection_is_read_only(api):
    _, _, _, engine = api
    from sqlalchemy.exc import InternalError

    with pytest.raises(InternalError):
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as c:
            with c.begin():
                c.execute(text("SET TRANSACTION READ ONLY"))
                c.execute(text("DELETE FROM data_releases"))


@pytest.fixture
def discovery(api):
    """Add varied identities only inside the disposable integration-test schema."""
    from sqlalchemy import insert, select

    from bakul_bijak.database import items, observations, premises

    client, path, _, engine = api
    with engine.begin() as c:
        snapshot = c.execute(select(observations.c.snapshot_id).limit(1)).scalar_one()
        c.execute(
            insert(items),
            [
                {
                    "release_id": path.name,
                    "item_code": code,
                    "item": name,
                    "unit": unit,
                    "item_group": "Other" if code == 4 else "Fresh",
                    "item_category": category,
                }
                for code, name, unit, category in [
                    (2, "TOMATO", "1kg", "SAYUR-SAYURAN"),
                    (3, "TELUR AYAM GRED B", "30 biji", "TELUR"),
                    (4, "100%_literal", "1kg", "SAYUR-SAYURAN"),
                ]
            ],
        )
        c.execute(
            insert(premises),
            {
                "release_id": path.name,
                "premise_code": 3,
                "premise": "C",
                "district_id": "pilot-district-1",
            },
        )
        c.execute(
            insert(observations),
            [
                {
                    "release_id": path.name,
                    "date": date.fromisoformat(day),
                    "premise_code": premise,
                    "item_code": code,
                    "price": price,
                    "snapshot_id": snapshot,
                }
                for day, premise, code, price in [
                    ("2026-10-14", 1, 2, "1.00"),
                    ("2026-10-15", 1, 2, "5.00"),
                    ("2026-10-13", 3, 2, "4.00"),
                    ("2026-10-17", 3, 2, "0.50"),
                    ("2026-10-08", 2, 2, "2.00"),
                    ("2026-10-15", 2, 3, "12.00"),
                ]
            ],
        )
    return client, path


def test_locations_use_published_native_labels_and_optional_state_filter(discovery):
    client, path = discovery
    result = client.get("/api/v1/locations").json()
    assert result["release_id"] == path.name
    assert result["states"] == ["Johor", "Perak"]
    assert [area["state"] for area in result["state_areas"]] == result["states"]
    filtered = client.get("/api/v1/locations", params={"state": "Perak"}).json()
    assert [d["district"] for d in filtered["districts"]] == ["Kinta"]
    assert filtered["state_areas"] == [result["state_areas"][1]]
    assert client.get("/api/v1/locations", params={"state": "Other"}).json()["districts"] == []


def test_state_comparison_uses_stores_across_the_state_and_exact_history_median(api):
    from sqlalchemy import insert, select

    from bakul_bijak.database import districts, observations, premises

    client, path, _, engine = api
    with engine.begin() as connection:
        snapshot = connection.execute(select(observations.c.snapshot_id).limit(1)).scalar_one()
        connection.execute(
            insert(districts),
            dict(release_id=path.name, district_id="muar", state="Johor", district="Muar"),
        )
        connection.execute(
            insert(premises),
            [
                dict(
                    release_id=path.name,
                    district_id="muar",
                    premise_code=code,
                    premise=f"Store {code}",
                )
                for code in (3, 4, 5)
            ],
        )
        connection.execute(
            insert(observations),
            [
                dict(
                    release_id=path.name,
                    snapshot_id=snapshot,
                    date=date(2026, 10, 8),
                    premise_code=code,
                    item_code=1,
                    price=Decimal(price),
                )
                for code, price in [(3, "8.01"), (4, "8.03"), (5, "9.00")]
            ],
        )

    area = client.get("/api/v1/locations", params={"state": "Johor"}).json()["state_areas"][0]
    assert area in client.get("/api/v1/data-status").json()["state_areas"]
    scope = {"district": area["district_id"], "release_id": path.name}
    current = {**scope, "as_of": "2026-10-11"}
    catalogue = client.get("/api/v1/items", params=current).json()
    assert catalogue["district"] == area
    assert catalogue["items"][0]["lowest_price"] == "8.01"
    assert catalogue["items"][0]["fresh_premise_count"] == 4
    prices = client.get("/api/v1/items/1/prices", params=current).json()
    assert [row["premise_code"] for row in prices["prices"]] == [3, 4, 5, 1]
    assert all(row["age_days"] == 3 for row in prices["prices"])
    assert client.get("/api/v1/items/1/prices", params=scope).json()["prices"] == []
    history = client.get(
        "/api/v1/items/1/history",
        params={
            **scope,
            "start": "2026-10-08",
            "end": "2026-10-09",
        },
    ).json()
    assert history["points"] == [
        {"date": "2026-10-08", "median_price": "8.515", "premise_count": 4},
        {"date": "2026-10-09", "median_price": None, "premise_count": 0},
    ]
    body = {**current, "items": [{"item_code": 1, "quantity": "1"}]}
    basket = client.post("/api/v1/basket/compare", json=body).json()
    assert basket["complete_count"] == 4
    assert basket["complete_stores"][0]["total"] == "8.01"
    assert client.get("/api/v1/store-locations", params=scope).json()["total_stores"] == 4
    nearby = client.post(
        "/api/v1/basket/compare",
        json={
            **body,
            "nearby": {"latitude": 1.5, "longitude": 103.7, "radius_km": 5},
        },
    ).json()
    assert nearby["nearby"]["district_store_count"] == 4
    assert nearby["nearby"]["excluded_location_count"] == 4
    assert client.get("/api/v1/items/1/forecast", params=scope).status_code == 404
    assert client.get("/api/v1/model-performance").status_code == 404
    assert client.get("/api/v1/items", params={"district": "state-unknown"}).status_code == 404


def test_english_search_matches_exact_source_identity_and_retains_malay_response(api):
    from sqlalchemy import insert

    from bakul_bijak.database import items

    client, path, _, engine = api
    with engine.begin() as connection:
        connection.execute(
            insert(items),
            [
                {
                    "release_id": path.name,
                    "item_code": 1110,
                    "item": "TELUR AYAM GRED B",
                    "unit": "30 biji",
                    "item_group": "BARANGAN SEGAR",
                    "item_category": "TELUR",
                },
                {
                    "release_id": path.name,
                    "item_code": 2086,
                    "item": "SAWI PENDEK/JEPUN/SIOW PAK CHOY (1KG)",
                    "unit": "2kg",
                    "item_group": "BARANGAN SEGAR",
                    "item_category": "SAYUR-SAYURAN",
                },
            ],
        )
    for query in ("grade b chicken eggs", "telur ayam gred b", "1110"):
        result = client.get("/api/v1/items", params={"district": "pilot-district-1", "q": query})
        assert result.status_code == 200
        (row,) = result.json()["items"]
        assert (row["item_code"], row["item"], row["unit"]) == (
            1110,
            "TELUR AYAM GRED B",
            "30 biji",
        )
    result = client.get(
        "/api/v1/items", params={"district": "pilot-district-1", "q": "short-stem pak choi"}
    )
    assert result.status_code == 200 and result.json()["items"] == []


def test_discovery_uses_latest_fresh_per_store_and_retains_items_without_prices(discovery):
    client, path = discovery
    result = client.get("/api/v1/items", params={"district": "pilot-district-1"}).json()
    assert result["release_id"] == path.name and result["as_of"] == "2026-10-16"
    assert result["total"] == 4 and len(result["categories"]) == 3
    categories = {entry["category"]: entry for entry in result["categories"]}
    assert categories["TELUR"] == {"category": "TELUR", "total": 1, "item_group": "Fresh"}
    assert categories["SAYUR-SAYURAN"] == {
        "category": "SAYUR-SAYURAN",
        "total": 2,
        "item_group": None,
    }
    chicken, tomato, eggs, never_observed = result["items"]
    assert tomato["lowest_price"] == "4.00"  # not old promo 1.00 or future 0.50
    assert tomato["fresh_premise_count"] == 2 and tomato["last_observed_on"] == "2026-10-15"
    assert chicken["status"] == "unavailable" and chicken["lowest_price"] is None
    assert chicken["last_observed_on"] == "2026-10-08"
    assert eggs["unit"] == "30 biji" and eggs["fresh_premise_count"] == 0
    assert never_observed["last_observed_on"] is None
    stores = client.get("/api/v1/items/2/prices", params={"district": "pilot-district-1"}).json()
    assert stores["prices"][0]["price"] == tomato["lowest_price"]
    assert stores["total"] == tomato["fresh_premise_count"]


@pytest.mark.parametrize(
    "query,codes",
    [
        ({"q": " ToMaTo "}, [2]),
        ({"q": "3"}, [3]),
        ({"q": "%_"}, [4]),
        ({"q": "' OR 1=1 --"}, []),
        ({"category": "TELUR"}, [3]),
        ({"category": "TELUR", "q": "tomato"}, []),
        ({"q": "no match"}, []),
        ({"q": "STRAẞE"}, []),
    ],
)
def test_discovery_search_is_literal_case_insensitive_and_filterable(discovery, query, codes):
    client, _ = discovery
    response = client.get("/api/v1/items", params={"district": "pilot-district-2", **query})
    assert response.status_code == 200
    assert [i["item_code"] for i in response.json()["items"]] == codes
    assert len(response.json()["categories"]) == 3
    assert response.json()["q"] == query.get("q", "").strip().lower()


def test_earliest_supported_date_is_empty_instead_of_overflowing(discovery):
    client, _ = discovery
    params = {"district": "pilot-district-1", "as_of": "0001-01-01"}
    result = client.get("/api/v1/items", params=params)
    assert result.status_code == 200
    assert all(i["lowest_price"] is None for i in result.json()["items"])
    assert client.get("/api/v1/items/2/prices", params=params).json()["total"] == 0


def test_discovery_pagination_is_stable_and_binds_filter_date_district_and_release(discovery):
    import base64
    import json

    client, path = discovery
    params = {"district": "pilot-district-1", "limit": 2, "release_id": path.name}
    first = client.get("/api/v1/items", params=params).json()
    assert [i["item_code"] for i in first["items"]] == [1, 2]
    second = client.get("/api/v1/items", params={**params, "cursor": first["next_cursor"]}).json()
    assert [i["item_code"] for i in second["items"]] == [3, 4]
    assert first["total"] == second["total"] == 4 and second["next_cursor"] is None
    for changed in [
        {"q": "tomato"},
        {"category": "TELUR"},
        {"as_of": "2026-10-11"},
        {"district": "pilot-district-2"},
    ]:
        assert (
            client.get(
                "/api/v1/items", params={**params, "cursor": first["next_cursor"], **changed}
            ).status_code
            == 422
        )
    for malformed in [
        "not-a-cursor",
        base64.urlsafe_b64encode(json.dumps([]).encode()).decode(),
        base64.urlsafe_b64encode(b'{"v":1,"after":true}').decode(),
    ]:
        assert (
            client.get("/api/v1/items", params={**params, "cursor": malformed}).status_code == 422
        )


def test_exact_metadata_distinguishes_units_and_district_coverage(discovery):
    client, _ = discovery
    result = client.get("/api/v1/items/3", params={"district": "pilot-district-2"}).json()
    assert result["item"]["unit"] == "30 biji"
    assert result["item"]["lowest_price"] == "12.00"
    assert result["available_series"] == ["observed_median"]
    assert (
        client.get("/api/v1/items/999", params={"district": "pilot-district-1"}).status_code == 404
    )


@pytest.mark.parametrize(
    "params,status",
    [
        ({"district": "unknown"}, 404),
        ({"as_of": "2026-10-17"}, 422),
        ({"limit": 0}, 422),
        ({"limit": 101}, 422),
        ({"q": "x" * 121}, 422),
        ({"category": "x" * 101}, 422),
        ({"cursor": "x" * 1025}, 422),
        ({"release_id": "00000000-0000-0000-0000-000000000000"}, 404),
    ],
)
def test_discovery_rejects_invalid_requests(discovery, params, status):
    client, _ = discovery
    result = client.get("/api/v1/items", params={"district": "pilot-district-1", **params})
    assert result.status_code == status and set(result.json()["error"]) == {"code", "message"}


def test_discovery_cursor_can_pin_original_after_active_release_changes(api, release_fixture):
    from sqlalchemy import insert

    from bakul_bijak.database import items

    client, original, settings, engine = api
    with engine.begin() as connection:
        connection.execute(
            insert(items),
            {
                "release_id": original.name,
                "item_code": 2,
                "item": "Unobserved tomato",
                "unit": "1kg",
                "item_group": "Fresh",
                "item_category": "SAYUR-SAYURAN",
            },
        )
    _, bundle = release_fixture
    params = {"district": "pilot-district-1", "limit": 1}
    first = client.get("/api/v1/items", params=params).json()
    revised = build_release([bundle(revised_price=12)], settings, as_of=date(2026, 11, 12))
    publish_release(engine, revised, settings)
    assert (
        client.get("/api/v1/items", params={**params, "cursor": first["next_cursor"]}).status_code
        == 422
    )
    pinned = client.get(
        "/api/v1/items",
        params={**params, "cursor": first["next_cursor"], "release_id": original.name},
    ).json()
    assert [i["item_code"] for i in pinned["items"]] == [2]
    assert (
        client.get("/api/v1/data-status", params={"release_id": original.name}).json()["release_id"]
        == original.name
    )
