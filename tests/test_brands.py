import base64
import hashlib
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, insert, select, update

from bakul_bijak.brands import BrandManifest, LogoAsset, publish_brands, read_chains
from bakul_bijak.database import (
    active_release,
    items,
    media_assets,
    observations,
    premise_chains,
    retail_chains,
)
from bakul_bijak.media import Asset
from bakul_bijak.publication import publish_release
from pipelines.ingest import build_release
from services.api.app import create_app


@pytest.fixture
def brand_file(tmp_path):
    data = base64.b64decode("UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA")
    digest = hashlib.sha256(data).hexdigest()
    key = f"chains/test-chain/{digest[:16]}/1-{digest[:12]}.webp"
    static = tmp_path / "static"
    (static / key).parent.mkdir(parents=True)
    (static / key).write_bytes(data)
    asset = {
        "kind": "retail_chain_logo",
        "alt": "Test chain logo",
        "title": "Test chain",
        "author": "Synthetic fixture",
        "source_url": "https://commons.wikimedia.org/wiki/File:Test.svg",
        "license_name": "Public domain",
        "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
        "changes": "Synthetic fixture",
        "trademark_notice": "Identification only; no affiliation.",
        "source_sha256": digest,
        "reviewed_on": "2026-11-15",
        "review_note": "Synthetic fixture only",
        "variants": [
            {"object_key": key, "width": 1, "height": 1, "bytes": len(data), "sha256": digest}
        ],
    }
    path = tmp_path / "brands.json"
    return path, static, asset


@pytest.fixture
def branded_api(postgres_engine, release_fixture, brand_file):
    settings, bundle = release_fixture
    release = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, release, settings)
    path, static, logo = brand_file
    manifest = {
        "version": 1,
        "chains": [{"chain_id": "test-chain", "chain_name": "Test chain", "logo": logo}],
        "premises": [
            {
                "premise_code": 1,
                "expected_premise": "A",
                "expected_address": "A address",
                "expected_district_id": "pilot-district-1",
                "reviewed_release_id": release.name,
                "chain_id": "test-chain",
                "review_note": "Exact synthetic branch reviewed",
            }
        ],
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")
    app = create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 2))
    with TestClient(app) as client:
        yield client, postgres_engine, release.name, path, static, manifest


def test_brand_schema_rejects_cross_chain_keys_duplicates_and_unsafe_metadata(brand_file):
    _, _, logo = brand_file
    assert LogoAsset.model_validate(logo).asset_id == LogoAsset.model_validate(logo).asset_id
    for patch in [
        {"source_url": "javascript:bad"},
        {"license_name": "Unknown"},
        {"kind": "illustrative_photo"},
        {"variants": [{**logo["variants"][0], "object_key": "../bad.webp"}]},
    ]:
        with pytest.raises(ValidationError):
            LogoAsset.model_validate({**logo, **patch})
    chain = {"chain_id": "test-chain", "chain_name": "Test chain", "logo": logo}
    branch = {
        "premise_code": 1,
        "expected_premise": "A",
        "expected_address": None,
        "expected_district_id": "pilot-district-1",
        "reviewed_release_id": "00000000-0000-4000-8000-000000000001",
        "chain_id": "test-chain",
        "review_note": "Reviewed synthetic fixture",
    }
    good = {"version": 1, "chains": [chain], "premises": [branch]}
    assert BrandManifest.model_validate(good).chains[0].chain_id == "test-chain"
    for bad in [
        {
            **good,
            "chains": [{**chain, "chain_id": "other"}],
            "premises": [{**branch, "chain_id": "other"}],
        },
        {**good, "chains": [chain, chain]},
        {**good, "premises": [branch, branch]},
        {**good, "premises": [{**branch, "chain_id": "unknown"}]},
        {**good, "chains": [{**chain, "logo": None}]},
    ]:
        with pytest.raises(ValidationError):
            BrandManifest.model_validate(bad)


def test_retailer_artwork_keeps_source_attribution_without_claiming_an_open_licence(brand_file):
    _, _, logo = brand_file
    artwork = {
        **logo,
        "license_name": "Retailer artwork",
        "license_url": logo["source_url"],
    }
    public = LogoAsset.model_validate(artwork).public("/media/")
    assert public["license_name"] == "Retailer artwork"
    assert public["license_url"] == public["source_url"]
    with pytest.raises(ValidationError, match="attribution must link to its source"):
        LogoAsset.model_validate({**artwork, "license_url": "https://unrelated.example/"})
    # The brand-only attribution mode must not loosen item-photo licence validation.
    photo = {
        **artwork,
        "kind": "illustrative_photo",
        "variants": [
            {
                **logo["variants"][0],
                "object_key": "items/1/" + "a" * 16 + "/1-" + "b" * 12 + ".webp",
            }
        ],
    }
    photo.pop("trademark_notice")
    with pytest.raises(ValidationError, match="Unsupported or inconsistent reviewed licence"):
        Asset.model_validate(photo)


def test_brand_publication_is_idempotent_and_does_not_change_price_release(branded_api):
    client, engine, release, path, static, _ = branded_api
    params = {"district": "pilot-district-1"}
    before = client.get("/api/v1/items/1/prices", params=params).json()
    assert before["prices"][0]["chain"] is None
    assert publish_brands(engine, path, static) == {"chains": 1, "mapped_premises": 1}
    publish_brands(engine, path, static)
    after = client.get("/api/v1/items/1/prices", params=params).json()
    assert {key: value for key, value in after["prices"][0].items() if key != "chain"} == {
        key: value for key, value in before["prices"][0].items() if key != "chain"
    }
    assert after["prices"][0]["chain"]["chain_id"] == "test-chain"
    assert after["prices"][0]["chain"]["logo"]["variants"][0]["url"].startswith(
        "/media/chains/test-chain/"
    )
    basket = client.post(
        "/api/v1/basket/compare",
        json={"district": "pilot-district-1", "items": [{"item_code": 1, "quantity": "2"}]},
    ).json()
    assert basket["complete_stores"][0]["chain"] == after["prices"][0]["chain"]
    assert basket["multi_store"]["lines"][0]["chain"] == after["prices"][0]["chain"]
    assert basket["complete_stores"][0]["total"] == "20.00"
    with engine.begin() as connection:
        connection.execute(
            insert(items).values(
                release_id=release,
                item_code=2,
                item="Other item",
                unit="pack",
                item_group="Fresh",
                item_category="Other",
            )
        )
    partial = client.post(
        "/api/v1/basket/compare",
        json={
            "district": "pilot-district-1",
            "items": [{"item_code": 1, "quantity": "1"}, {"item_code": 2, "quantity": "1"}],
        },
    ).json()
    assert partial["partial_stores"][0]["chain"] == after["prices"][0]["chain"]
    assert partial["partial_stores"][0]["total"] is None
    assert partial["multi_store"]["lines"][1]["chain"] is None
    other = client.get("/api/v1/items/1/prices", params={"district": "pilot-district-2"}).json()
    assert other["prices"][0]["chain"] is None
    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(retail_chains)).scalar_one() == 1
        assert (
            connection.execute(select(func.count()).select_from(premise_chains)).scalar_one() == 1
        )
        assert connection.execute(select(func.count()).select_from(observations)).scalar_one() == 16
        assert str(connection.execute(select(active_release.c.release_id)).scalar_one()) == release
        assert read_chains(connection, release, [], "/media/") == {}
        cdn = read_chains(connection, release, [1], "https://cdn.example.test/media/")
        assert cdn[1]["logo"]["variants"][0]["url"].startswith(
            "https://cdn.example.test/media/chains/"
        )


@pytest.mark.parametrize(
    "column,value",
    [
        ("expected_premise", "Other"),
        ("expected_address", "Other address"),
        ("expected_district_id", "pilot-district-2"),
    ],
)
def test_read_guards_every_branch_identity_field(branded_api, column, value):
    client, engine, _, path, static, _ = branded_api
    publish_brands(engine, path, static)
    with engine.begin() as connection:
        connection.execute(update(premise_chains).values(**{column: value}))
    result = client.get("/api/v1/items/1/prices", params={"district": "pilot-district-1"}).json()
    assert result["prices"][0]["chain"] is None
    assert result["prices"][0]["price"] == "10.00"


def test_invalid_optional_logo_and_withdrawals_keep_comparison_available(branded_api):
    client, engine, _, path, static, manifest = branded_api
    publish_brands(engine, path, static)
    with engine.begin() as connection:
        connection.execute(update(media_assets).values(metadata={"kind": "wrong"}))
    params = {"district": "pilot-district-1"}
    result = client.get("/api/v1/items/1/prices", params=params).json()
    assert result["prices"][0]["chain"]["logo"] is None
    assert result["prices"][0]["price"] == "10.00"
    manifest["chains"][0]["logo"] = None
    manifest["chains"][0]["fallback_reason"] = "Withdrawn after source review"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    publish_brands(engine, path, static)
    assert (
        client.get("/api/v1/items/1/prices", params=params).json()["prices"][0]["chain"]["logo"]
        is None
    )
    manifest["premises"][0]["chain_id"] = None
    path.write_text(json.dumps(manifest), encoding="utf-8")
    publish_brands(engine, path, static)
    assert client.get("/api/v1/items/1/prices", params=params).json()["prices"][0]["chain"] is None


def test_bad_file_or_identity_cannot_partially_publish(branded_api):
    _, engine, _, path, static, manifest = branded_api
    manifest["premises"][0]["expected_address"] = "Not reviewed"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="source identity"):
        publish_brands(engine, path, static)
    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(retail_chains)).scalar_one() == 0
    manifest["premises"][0]["expected_address"] = "A address"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (static / manifest["chains"][0]["logo"]["variants"][0]["object_key"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="reviewed bytes"):
        publish_brands(engine, path, static)
