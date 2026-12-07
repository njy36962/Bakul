"""Public forecast requests remain closed without disturbing observed-price reads."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select

from bakul_bijak.database import active_release, job_runs, observations
from bakul_bijak.publication import publish_release
from pipelines.ingest import build_release
from services.api.app import create_app
from services.api.schemas import ForecastResponse


@pytest.fixture
def forecast_api(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    release = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, release, settings)
    with TestClient(
        create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 12))
    ) as client:
        yield client, release, settings, postgres_engine, bundle


def test_current_forecast_is_typed_unavailable_and_read_only(forecast_api):
    client, release, _, engine, _ = forecast_api
    with engine.connect() as c:
        before = (
            c.scalar(select(func.count()).select_from(job_runs)),
            c.scalar(select(func.count()).select_from(observations)),
        )
    for district in ["pilot-district-1", "pilot-district-2"]:
        response = client.get("/api/v1/items/1/forecast", params={"district": district})
        assert response.status_code == 200
        body = response.json()
        assert body["release_id"] == release.name and body["as_of"] == "2026-10-12"
        assert body["item"]["item_code"] == 1 and body["item"]["item"] == "Chicken"
        assert body["item"]["unit"] == "1kg" and body["district"]["district_id"] == district
        assert body["status"] == "unavailable" and body["reason"] == "evaluation_in_progress"
        assert body["forecast_enabled"] is False and body["forecast"] is None
        assert body["series_kind"] == "fixed_store_panel_median"
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-request-id"]
        assert not {"estimate", "points", "generated_at", "model_path"} & body.keys()
    with engine.connect() as c:
        assert c.scalar(select(active_release.c.release_id)) == release.name
        assert before == (
            c.scalar(select(func.count()).select_from(job_runs)),
            c.scalar(select(func.count()).select_from(observations)),
        )
    # Existing observed endpoints remain useful independently of the forecast gate.
    prices = client.get(
        "/api/v1/items/1/prices", params={"district": "pilot-district-1", "as_of": "2026-10-07"}
    ).json()
    assert prices["prices"][0]["price"] == "10.00"


def test_historical_and_retained_release_contexts_are_explicit(forecast_api):
    client, original, settings, engine, bundle = forecast_api
    newer = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    publish_release(engine, newer, settings)
    params = {"district": "pilot-district-1", "release_id": original.name}
    retained = client.get("/api/v1/items/1/forecast", params=params).json()
    assert retained["release_id"] == original.name and retained["reason"] == "release_not_current"
    historical = client.get(
        "/api/v1/items/1/forecast", params=params | {"as_of": "2026-10-07"}
    ).json()
    assert historical["as_of"] == "2026-10-07"
    assert historical["reason"] == "historical_comparison" and historical["forecast"] is None
    current = client.get("/api/v1/items/1/forecast", params={"district": "pilot-district-1"}).json()
    assert current["release_id"] == newer.name and current["reason"] == "evaluation_in_progress"


def test_forecast_request_validation_and_unknown_identities(forecast_api):
    client, _, _, _, _ = forecast_api
    for item, params, expected in [
        (1, {"district": "pilot-district-1", "as_of": "2026-10-13"}, 422),
        (1, {"district": "pilot-district-1", "as_of": "2026-02-30"}, 422),
        (1, {"district": "missing"}, 404),
        (999, {"district": "pilot-district-1"}, 404),
        (0, {"district": "pilot-district-1"}, 422),
        (1, {"district": "pilot-district-1", "release_id": "bad"}, 422),
        (1, {"district": "pilot-district-1", "preview": "true"}, 422),
        (1, {"district": "pilot-district-1", "forecast_enabled": "true"}, 422),
        (1, {"district": "pilot-district-1", "model_run": "../../private"}, 422),
        (
            1,
            {"district": "pilot-district-1", "release_id": "00000000-0000-4000-8000-000000000001"},
            404,
        ),
    ]:
        response = client.get(f"/api/v1/items/{item}/forecast", params=params)
        assert response.status_code == expected, response.text
        assert response.headers["cache-control"] == "no-store"
        assert set(response.json()) == {"error"}
    assert (
        client.get(
            "/api/v1/items/1/forecast?district=pilot-district-1&district=pilot-district-2"
        ).status_code
        == 422
    )


def test_empty_dataset_does_not_manufacture_a_forecast(postgres_engine, release_fixture):
    settings, _ = release_fixture
    with TestClient(create_app(settings, engine=postgres_engine)) as client:
        response = client.get("/api/v1/items/1/forecast", params={"district": "pilot-district-1"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "dataset_unavailable"


def test_forecast_response_cannot_carry_candidate_values_or_claim_approval(forecast_api):
    client, _, _, _, _ = forecast_api
    payload = client.get("/api/v1/items/1/forecast", params={"district": "pilot-district-1"}).json()
    for patch in [
        {"forecast": {"estimate": "10.25"}},
        {"forecast_enabled": True},
        {"status": "available"},
        {"points": [{"estimate": "10.25"}]},
        {"confidence": "high"},
        {"reason": "approved"},
    ]:
        with pytest.raises(ValidationError):
            ForecastResponse.model_validate(payload | patch)
