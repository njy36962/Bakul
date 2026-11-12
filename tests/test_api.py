from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from bakul_core.price_service import PriceService
from bakul_core.publication import publish_release
from bakul_core.repository import PriceRepository
from pipelines.ingest import build_release
from services.api.app import create_app


@pytest.fixture
def api(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    path = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, path, settings)
    app = create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 12))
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


def test_freshness_boundary_and_default_today_do_not_make_stale_data_recent(api):
    client, _, _, _ = api
    base = {"district": "pilot-district-2"}
    inclusive = client.get("/api/v1/items/1/prices", params={**base, "as_of": "2026-10-11"}).json()
    assert inclusive["prices"][0]["age_days"] == 3
    stale = client.get("/api/v1/items/1/prices", params=base).json()
    assert stale["as_of"] == "2026-10-12"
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
        ("prices", {"as_of": "2026-10-13"}),
        ("prices", {"max_age_days": 4}),
        ("prices", {"limit": 101}),
        ("prices", {"offset": -1}),
        ("history", {"start": "2026-10-12", "end": "2026-10-01"}),
        ("history", {"start": "2024-01-01", "end": "2026-10-01"}),
        ("history", {"end": "2026-10-13"}),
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
    from bakul_core.config import Settings

    settings = Settings(database_url="postgresql+psycopg://invalid:invalid@127.0.0.1:1/invalid")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health/live").status_code == 200
        result = client.get("/api/v1/data-status")
        assert result.status_code == 503
        assert "invalid" not in result.text


def test_status_keeps_source_freshness_separate_from_job_time(api):
    client, path, _, _ = api
    result = client.get("/api/v1/data-status").json()
    assert result["status"] == "stale" and result["source_age_days"] == 4
    assert result["max_observed_on"] == "2026-10-08"
    assert result["forecast_enabled"] is False
    assert result["last_attempt"]["status"] == "succeeded"
    assert all("storage_path" not in source for source in result["sources"])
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
