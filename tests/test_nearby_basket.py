import hashlib
import json
from datetime import date
from urllib.parse import parse_qs, urlsplit

import duckdb
import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from bakul_bijak.database import active_release, premises
from bakul_bijak.nearby import distance_km
from bakul_bijak.publication import publish_release
from bakul_bijak.store_locations import LocationReview, import_reviews
from pipelines.download import digest
from pipelines.ingest import build_release
from pipelines.serving_ingest import correct_release
from services.api.app import create_app


@pytest.fixture
def nearby_api(postgres_engine, release_fixture, tmp_path):
    settings, bundle = release_fixture
    pilot = yaml.safe_load(settings.pilot_path.read_text())
    pilot["items"].append(dict(item_code=2, item="Eggs", unit="10 biji", item_category="TELUR"))
    settings.pilot_path.write_text(yaml.safe_dump(pilot))
    path = bundle()
    manifest = json.loads(path.read_text())
    with duckdb.connect() as c:
        for source in manifest["sources"]:
            name = source["dataset"]
            c.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet(?)", [source["path"]])
            if name == "lookup_item":
                c.execute("INSERT INTO lookup_item VALUES (2,'Eggs','10 biji','Fresh','TELUR')")
            elif name == "lookup_premise":
                for code in [3, 4, 5, 6]:
                    c.execute(
                        "INSERT INTO lookup_premise VALUES "
                        "(?,?,?,'Supermarket','Johor','Johor Bahru')",
                        [code, f"Store {code}", f"Address {code}"],
                    )
            else:
                c.execute(
                    "INSERT INTO pricecatcher SELECT date,premise_code,2,12.0 "
                    "FROM pricecatcher WHERE item_code=1"
                )
                for code, price in [(3, 9), (4, 6), (5, 7), (6, 8.5)]:
                    c.execute(
                        "INSERT INTO pricecatcher SELECT date,?,item_code,? "
                        "FROM pricecatcher WHERE premise_code=1 AND item_code=1",
                        [code, price],
                    )
            output = tmp_path / f"nearby-{name}.parquet"
            c.execute(f"COPY {name} TO ? (FORMAT PARQUET)", [str(output)])
            source.update(path=str(output), sha256=digest(output), bytes=output.stat().st_size)
    path.write_text(json.dumps(manifest))
    release = build_release([path], settings, as_of=date(2026, 10, 8))
    publish_release(postgres_engine, release, settings)
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    sha = hashlib.sha256(b"Synthetic nearby evidence").hexdigest()
    (evidence / sha).write_bytes(b"Synthetic nearby evidence")
    reviews = []
    for code, lat in [
        (1, "1.500000"),
        (3, "1.520000"),
        (4, "1.580000"),
        (5, "1.501000"),
        (6, "1.526981"),
    ]:
        reviews.append(
            dict(
                premise_code=code,
                reviewed_release_id=release.name,
                expected_premise="A" if code == 1 else f"Store {code}",
                expected_address="A address" if code == 1 else f"Address {code}",
                expected_district_id="pilot-district-1",
                status="pending" if code == 5 else "verified",
                latitude=lat,
                longitude="103.700000",
                precision="building",
                source_name="Synthetic",
                source_url="https://example.test/branch",
                evidence_sha256=sha,
                reviewed_by="Test reviewer",
                reviewed_on="2026-10-08",
                review_note="Synthetic geographic comparison fixture",
            )
        )
    review_path = tmp_path / "reviews.json"
    review_path.write_text(
        json.dumps(dict(version=1, kind="premise_location_reviews", reviews=reviews))
    )
    import_reviews(postgres_engine, review_path, evidence)
    with TestClient(
        create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 8))
    ) as client:
        yield client, release, postgres_engine, settings


def request(radius=3, **changes):
    return (
        dict(
            district="pilot-district-1",
            as_of="2026-10-08",
            limit=1,
            items=[dict(item_code=1, quantity="1", expected_item="Chicken", expected_unit="1kg")],
            nearby=dict(latitude=1.5, longitude=103.7, radius_km=radius),
        )
        | changes
    )


def test_filter_precedes_limit_rank_and_item_minimum(nearby_api):
    client, release, _, _ = nearby_api
    result = client.post("/api/v1/basket/compare", json=request(release_id=release.name))
    assert result.status_code == 200
    body = result.json()
    assert body["complete_count"] == 2 and len(body["complete_stores"]) == 1
    assert body["complete_stores"][0]["premise_code"] == 3
    assert body["complete_stores"][0]["total"] == "9.00"
    assert body["multi_store"]["total"] == "9.00"
    assert body["nearby"] == dict(
        origin_latitude=1.5,
        origin_longitude=103.7,
        radius_km=3,
        district_store_count=5,
        verified_location_count=4,
        estimated_location_count=0,
        estimated_within_radius_count=0,
        excluded_location_count=1,
        within_radius_count=2,
        outside_radius_count=2,
        distance_method="great_circle",
        navigation_available=True,
    )
    store = body["complete_stores"][0]
    assert store["distance_km"] == 2.224
    assert store["directions"]["google_maps"].startswith(
        "https://www.google.com/maps/dir/?api=1&destination=1.520000%2C103.700000"
    )
    assert "ll=1.520000%2C103.700000" in store["directions"]["waze"]
    assert set(parse_qs(urlsplit(store["directions"]["google_maps"]).query)) == {
        "api",
        "destination",
    }
    assert set(parse_qs(urlsplit(store["directions"]["waze"]).query)) == {"ll", "navigate"}
    assert result.headers["cache-control"] == "no-store"
    # Store 6 is only a fraction of a metre outside the radius; rounded distance cannot admit it.
    assert 3 < distance_km(1.5, 103.7, 1.526981, 103.7) < 3.0005
    ten = client.post("/api/v1/basket/compare", json=request(10)).json()
    assert ten["complete_count"] == 4 and ten["multi_store"]["total"] == "6.00"
    five = client.post("/api/v1/basket/compare", json=request(5)).json()
    assert five["complete_count"] == 3 and five["multi_store"]["total"] == "8.50"
    baseline = client.post("/api/v1/basket/compare", json=request(nearby=None)).json()
    assert baseline["complete_count"] == 5 and baseline["nearby"] is None


def test_estimated_location_enters_radius_without_navigation(nearby_api, tmp_path):
    client, release, engine, _ = nearby_api
    path = tmp_path / "reviews.json"
    manifest = json.loads(path.read_text())
    pending = LocationReview.model_validate(
        next(review for review in manifest["reviews"] if review["premise_code"] == 5)
    )
    assert pending.premise_code == 5 and pending.status == "pending"
    manifest["reviews"] = [
        dict(
            pending.model_dump(mode="json"),
            status="estimated",
            precision="approximate",
            supersedes_review_id=pending.review_id,
        )
    ]
    path.write_text(json.dumps(manifest))
    assert import_reviews(engine, path, tmp_path / "evidence")["added_reviews"] == 1
    locations = client.get(
        "/api/v1/store-locations", params={"district": "pilot-district-1"}
    ).json()
    assert (
        locations["verified_count"],
        locations["estimated_count"],
        locations["excluded_count"],
    ) == (4, 1, 0)
    assert (
        next(p for p in locations["locations"] if p["premise_code"] == 5)["precision"]
        == "approximate"
    )
    response = client.post("/api/v1/basket/compare", json=request(release_id=release.name, limit=5))
    assert response.status_code == 200
    result = response.json()
    assert result["nearby"]["estimated_within_radius_count"] == 1
    assert result["nearby"]["within_radius_count"] == 3
    estimated, verified, *_ = result["complete_stores"]
    assert estimated["premise_code"] == 5 and estimated["estimated_location"]
    assert estimated["distance_km"] == 0.111 and estimated["directions"] is None
    assert verified["directions"] and not verified["estimated_location"]


def test_location_list_coverage_empty_radius_stale_and_district_scope(nearby_api):
    client, release, _, _ = nearby_api
    locations = client.get(
        "/api/v1/store-locations", params=dict(district="pilot-district-1", release_id=release.name)
    )
    assert locations.status_code == 200
    body = locations.json()
    assert body["total_stores"] == 5 and body["verified_count"] == 4 and body["excluded_count"] == 1
    assert {p["premise_code"] for p in body["locations"]} == {1, 3, 4, 6}
    assert all(
        isinstance(p["latitude"], float) and p["precision"] == "building" for p in body["locations"]
    )
    empty = client.post(
        "/api/v1/basket/compare",
        json=request(nearby=dict(latitude=4.6, longitude=101.1, radius_km=10)),
    ).json()
    assert empty["status"] == "unavailable" and empty["nearby"]["within_radius_count"] == 0
    assert empty["multi_store"]["total"] is None
    other = client.get("/api/v1/store-locations", params=dict(district="pilot-district-2")).json()
    assert other["total_stores"] == 1 and not other["locations"]
    with TestClient(
        create_app(nearby_api[3], engine=nearby_api[2], today=lambda: date(2026, 10, 16))
    ) as later:
        stale = later.post("/api/v1/basket/compare", json=request(as_of="2026-10-16")).json()
        assert stale["unavailable_count"] == 2 and stale["complete_count"] == 0
        assert stale["multi_store"]["total"] is None
    assert client.get("/api/v1/store-locations", params=dict(district="unknown")).status_code == 404


def test_historical_navigation_and_active_identity_guard(nearby_api):
    client, release, engine, settings = nearby_api
    past = client.post("/api/v1/basket/compare", json=request(as_of="2026-10-07")).json()
    assert not past["nearby"]["navigation_available"]
    assert past["complete_stores"][0]["distance_km"] is not None
    assert past["complete_stores"][0]["directions"] is None
    newer = correct_release(release, settings)
    publish_release(engine, newer, settings)
    old = client.post("/api/v1/basket/compare", json=request(release_id=release.name)).json()
    assert not old["nearby"]["navigation_available"]
    with engine.begin() as c:
        c.execute(
            update(premises)
            .where(premises.c.release_id == newer.name, premises.c.premise_code == 1)
            .values(address="Moved branch")
        )
    data = client.get(
        "/api/v1/store-locations", params=dict(district="pilot-district-1", release_id=release.name)
    ).json()
    assert 1 not in {p["premise_code"] for p in data["locations"]}


def test_partial_baskets_and_missing_active_release(nearby_api):
    client, release, engine, _ = nearby_api
    body = request(
        items=[dict(item_code=1, quantity="1"), dict(item_code=2, quantity="1")], limit=25
    )
    result = client.post("/api/v1/basket/compare", json=body).json()
    assert result["complete_count"] == 1 and result["partial_count"] == 1
    assert result["complete_stores"][0]["total"] == "22.00"
    assert result["partial_stores"][0]["subtotal"] == "9.00"
    assert result["partial_stores"][0]["total"] is None
    assert result["partial_stores"][0]["missing_item_codes"] == [2]
    with engine.begin() as c:
        c.execute(delete(active_release))
    empty = client.get(
        "/api/v1/store-locations", params=dict(district="pilot-district-1", release_id=release.name)
    )
    assert empty.status_code == 200 and empty.json()["verified_count"] == 0
    result = client.post("/api/v1/basket/compare", json=body | dict(release_id=release.name))
    assert result.status_code == 200 and result.json()["nearby"]["navigation_available"] is False


@pytest.mark.parametrize(
    "nearby",
    [
        dict(latitude=True, longitude=103.7, radius_km=3),
        dict(latitude="1.5", longitude=103.7, radius_km=3),
        dict(latitude=91, longitude=103.7, radius_km=3),
        dict(latitude=1.5, longitude=181, radius_km=3),
        dict(latitude=1.5, longitude=103.7, radius_km=4),
        dict(latitude=1.5, radius_km=3),
    ],
)
def test_invalid_origins_rejected(nearby_api, nearby):
    assert (
        nearby_api[0].post("/api/v1/basket/compare", json=request(nearby=nearby)).status_code == 422
    )
