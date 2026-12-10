"""Retired forecast API endpoints stay unavailable without affecting observed reads."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from bakul_bijak.publication import publish_release
from pipelines.ingest import build_release
from services.api.app import create_app


@pytest.fixture
def retired_api(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    release = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, release, settings)
    with TestClient(
        create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 12))
    ) as client:
        yield client


def test_retired_forecast_routes_return_404_while_observed_reads_remain_usable(retired_api):
    for path in (
        "/api/v1/items/1/forecast?district=pilot-district-1",
        "/api/v1/model-performance",
    ):
        response = retired_api.get(path)
        assert response.status_code == 404
        assert response.headers["cache-control"] == "no-store"

    status = retired_api.get("/api/v1/data-status").json()
    assert status["forecast_enabled"] is False
    prices = retired_api.get(
        "/api/v1/items/1/prices", params={"district": "pilot-district-1", "as_of": "2026-10-07"}
    ).json()
    assert prices["prices"][0]["price"] == "10.00"
