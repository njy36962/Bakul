import base64
import hashlib
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, update

from bakul_bijak.config import Settings
from bakul_bijak.database import active_release, item_media, media_assets, observations
from bakul_bijak.media import Asset, Manifest, publish_media
from bakul_bijak.publication import publish_release
from pipelines.ingest import build_release
from services.api.app import create_app


@pytest.fixture
def media_file(tmp_path):
    image = base64.b64decode("UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA")
    digest = hashlib.sha256(image).hexdigest()
    key = f"items/1/{digest[:16]}/1-{digest[:12]}.webp"
    static = tmp_path / "static"
    (static / key).parent.mkdir(parents=True)
    (static / key).write_bytes(image)
    asset = {
        "kind": "illustrative_photo",
        "alt": "Illustrative chicken photograph",
        "title": "Test photograph",
        "author": "Test photographer",
        "source_url": "https://commons.wikimedia.org/wiki/File:Test.jpg",
        "license_name": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "changes": "Resized and converted to WebP",
        "source_sha256": digest,
        "reviewed_on": "2026-11-13",
        "review_note": "Synthetic fixture, not a real product claim",
        "variants": [
            {"object_key": key, "width": 1, "height": 1, "bytes": len(image), "sha256": digest}
        ],
    }
    manifest = {
        "version": 1,
        "items": [
            {"item_code": 1, "expected_item": "Chicken", "expected_unit": "1kg", "asset": asset}
        ],
    }
    path = tmp_path / "media.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path, static, manifest


def test_asset_metadata_rejects_unsafe_paths_links_licences_and_html(media_file):
    _, _, manifest = media_file
    asset = manifest["items"][0]["asset"]
    assert Asset.model_validate(asset).asset_id == Asset.model_validate(asset).asset_id
    for change in [
        {"source_url": "javascript:alert(1)"},
        {"license_url": "https://unknown.test/permission"},
        {"author": "<script>bad</script>"},
        {"license_name": "All rights reserved"},
        {"variants": [{**asset["variants"][0], "object_key": "../outside.webp"}]},
        {"variants": asset["variants"] * 2},
    ]:
        with pytest.raises(ValidationError):
            Asset.model_validate({**asset, **change})
    with pytest.raises(ValidationError):
        Manifest.model_validate({"version": 1, "items": manifest["items"] * 2})


def test_pricecatcher_photo_requires_url_for_its_exact_item_code(media_file):
    _, _, manifest = media_file
    binding = manifest["items"][0]
    binding["asset"].update(
        source_url="https://myharga.kpdn.gov.my/myharga/mobile/apps/1.png",
        license_name="KPDN permission for Bakul",
        license_url="https://pricecatcher.kpdn.gov.my/portal/terms",
    )
    assert Manifest.model_validate(manifest).items[0].item_code == 1

    for source in (
        "https://myharga.kpdn.gov.my/myharga/mobile/apps/2.png",
        "https://example.com/myharga/mobile/apps/1.png",
    ):
        binding["asset"]["source_url"] = source
        with pytest.raises(ValidationError, match="exact item code"):
            Manifest.model_validate(manifest)


@pytest.mark.parametrize(
    "base",
    [
        "javascript:bad/",
        "//external.test/",
        "https://user:pass@example.com/",
        "/media/../other/",
        "https://cdn.test/media/?x=1",
        "http://cdn.test/",
    ],
)
def test_media_base_rejects_unsafe_configuration(base):
    with pytest.raises(ValidationError):
        Settings(media_base_url=base)


def test_media_publication_is_idempotent_independent_and_guarded(
    postgres_engine,
    release_fixture,
    media_file,
):
    settings, bundle = release_fixture
    release = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, release, settings)
    path, static, manifest = media_file
    assert publish_media(postgres_engine, path, static, settings) == 1
    assert publish_media(postgres_engine, path, static, settings) == 1
    with postgres_engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(media_assets)) == 1
        assert c.scalar(select(active_release.c.release_id)) == release.name
        assert c.scalar(select(func.count()).select_from(observations)) == 16
    app = create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 8))
    with TestClient(app) as client:
        catalogue = client.get("/api/v1/items", params={"district": "pilot-district-1"}).json()
        image = catalogue["items"][0]["image"]
        assert image["kind"] == "illustrative_photo" and image["author"] == "Test photographer"
        assert image["variants"][0]["url"].startswith("/media/items/1/")
        assert "source_sha256" not in image and "object_key" not in image["variants"][0]
        for endpoint in ["", "/prices", "/history"]:
            result = client.get(
                "/api/v1/items/1" + endpoint, params={"district": "pilot-district-1"}
            ).json()
            assert result["item"]["image"]["asset_id"] == image["asset_id"]
            assert result["release_id"] == release.name
        with postgres_engine.begin() as c:
            c.execute(update(item_media).values(expected_unit="30 biji"))
        assert (
            client.get("/api/v1/items/1", params={"district": "pilot-district-1"}).json()["item"][
                "image"
            ]
            is None
        )
    assert publish_media(postgres_engine, path, static, settings) == 1
    settings_cdn = settings.model_copy(
        update={"media_base_url": "https://cdn.example.test/assets/"}
    )
    with TestClient(
        create_app(settings_cdn, engine=postgres_engine, today=lambda: date(2026, 10, 8))
    ) as client:
        image = client.get("/api/v1/items/1", params={"district": "pilot-district-1"}).json()[
            "item"
        ]["image"]
        assert image["variants"][0]["url"].startswith("https://cdn.example.test/assets/items/1/")
    manifest["items"][0].update(asset=None, fallback_reason="Withdrawn image")
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert publish_media(postgres_engine, path, static, settings) == 0
    with postgres_engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(item_media)) == 0
        assert c.scalar(select(func.count()).select_from(media_assets)) == 1


def test_invalid_media_does_not_publish_any_bindings(postgres_engine, release_fixture, media_file):
    settings, _ = release_fixture
    path, static, manifest = media_file
    manifest["items"][0]["expected_unit"] = "30 biji"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="identity"):
        publish_media(postgres_engine, path, static, settings)
    manifest["items"][0]["expected_unit"] = "1kg"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    (static / manifest["items"][0]["asset"]["variants"][0]["object_key"]).write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="reviewed bytes"):
        publish_media(postgres_engine, path, static, settings)
    with postgres_engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(item_media)) == 0


def test_malformed_optional_metadata_falls_back_without_losing_prices(
    postgres_engine,
    release_fixture,
    media_file,
):
    settings, bundle = release_fixture
    publish_release(
        postgres_engine, build_release([bundle()], settings, as_of=date(2026, 11, 12)), settings
    )
    path, static, _ = media_file
    publish_media(postgres_engine, path, static, settings)
    with postgres_engine.begin() as c:
        c.execute(update(media_assets).values(metadata={"invalid": True}))
    with TestClient(
        create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 8))
    ) as client:
        result = client.get("/api/v1/items/1/prices", params={"district": "pilot-district-1"})
        assert result.status_code == 200
        assert result.json()["item"]["image"] is None
        assert result.json()["prices"][0]["price"] == "10.00"
