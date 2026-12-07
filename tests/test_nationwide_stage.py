import json
from datetime import date

import duckdb
import pytest
from sqlalchemy import select, text

from bakul_bijak import publication
from bakul_bijak.database import active_release, data_releases, job_runs
from bakul_bijak.publication import PublicationError, publish_release
from pipelines.download import digest
from pipelines.ingest import verify_release
from pipelines.nationwide_stage import build_release
from pipelines.refresh import refresh


def retail_bundle(bundle, month, extra):
    manifest = bundle(month, special=extra)
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    with duckdb.connect() as c:
        for source in metadata["sources"]:
            path = source["path"]
            if source["dataset"] == "lookup_premise":
                c.execute("CREATE TABLE shops AS SELECT * FROM read_parquet(?)", [path])
                c.execute("""
                    UPDATE shops SET premise_type='Pasar Raya / Supermarket';
                    INSERT INTO shops VALUES
                      (3,'C','C address','Kedai Serbaneka','Johor','Johor Bahru'),
                      (4,'D','D address','Hypermarket','Johor','Johor Bahru'),
                      (5,'E','E address','Pasar Basah ','Johor','Johor Bahru');
                """)
                c.execute("COPY shops TO ? (FORMAT PARQUET, OVERWRITE TRUE)", [path])
            elif source["dataset"] == "lookup_item":
                c.execute("CREATE TABLE products AS SELECT * FROM read_parquet(?)", [path])
                c.execute("INSERT INTO products VALUES (2,'Tea','500g','Dry','Tea')")
                c.execute("COPY products TO ? (FORMAT PARQUET, OVERWRITE TRUE)", [path])
            source["sha256"] = digest(manifest.parent / f"{source['dataset']}.parquet")
            source["bytes"] = (manifest.parent / f"{source['dataset']}.parquet").stat().st_size
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    return manifest


def test_nationwide_uses_reporting_retailers_and_observed_item_district_pairs(release_fixture):
    settings, bundle = release_fixture
    october = retail_bundle(bundle, "2026-10", [("2026-10-01", 4, 1, 9)])
    november = retail_bundle(
        bundle,
        "2026-11",
        [
            ("2026-11-01", 3, 1, 10),  # Convenience store with an otherwise valid price.
            ("2026-11-01", 4, 1, 0),  # Retailer with no valid coverage-month price.
            ("2026-11-01", 5, 1, 10.01),
            ("2026-11-01", 2, 2, 15),
            ("2026-11-02", 2, 2, 15.011),  # A fractional-sen record.
        ],
    )
    cutoff = date(2026, 11, 21)
    release = build_release([october, november], settings, "2026-11", as_of=cutoff)
    assert build_release([november, october], settings, "2026-11", as_of=cutoff) == release
    verified = verify_release(release)
    assert verified["counts"]["coverage_items"] == 2
    assert verified["counts"]["coverage_premises"] == 3
    assert verified["counts"]["pilot_quarantined"] == 1
    with duckdb.connect() as c:
        assert c.execute(
            "SELECT DISTINCT premise_code FROM read_parquet(?) ORDER BY 1",
            [str(release / "published_observations.parquet")],
        ).fetchall() == [(1,), (2,), (5,)]
        assert c.execute(
            "SELECT DISTINCT district_id FROM read_parquet(?) WHERE item_code=2",
            [str(release / "daily_item_district.parquet")],
        ).fetchall() == [("pilot-district-2",)]
        assert c.execute(
            """SELECT median_price::VARCHAR FROM read_parquet(?)
            WHERE item_code=1 AND date='2026-11-01' AND district_id='pilot-district-1'""",
            [str(release / "daily_item_district.parquet")],
        ).fetchone() == ("10.005",)


def test_nationwide_cannot_publish_to_the_pilot_database(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    source = retail_bundle(bundle, "2026-11", [])
    release = build_release([source], settings, "2026-11", as_of=date(2026, 11, 21))
    with pytest.raises(PublicationError, match="Nationwide staging requires database"):
        publish_release(postgres_engine, release, settings)
    with postgres_engine.connect() as c:
        assert c.scalar(select(active_release.c.release_id)) is None
        assert c.scalar(select(data_releases.c.id)) is None


def test_nationwide_refresh_retains_scope_and_active_release_through_rollover(
    postgres_engine, release_fixture, tmp_path, monkeypatch
):
    from importlib import import_module

    module = import_module("pipelines.refresh")
    settings, bundle = release_fixture
    with postgres_engine.connect() as connection:
        test_database = connection.scalar(text("SELECT current_database()"))
    monkeypatch.setattr(publication, "NATIONWIDE_STAGING_DATABASE", test_database)
    monkeypatch.setattr(module, "NATIONWIDE_STAGING_DATABASE", test_database)
    monkeypatch.setattr(module, "malaysia_today", lambda: date(2026, 12, 9))

    def archive(month, extra):
        path = tmp_path / "raw" / month / "manifest.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(retail_bundle(bundle, month, extra).read_bytes())
        return path

    november = archive("2026-11", [])
    initial = refresh(
        settings,
        postgres_engine,
        month="2026-11",
        raw_root=november.parents[1],
        nationwide=True,
        offline=True,
    )
    older = build_release([november], settings, "2026-11", as_of=date(2026, 11, 7))

    def download(month, _):
        assert month == "2026-12"
        archive(month, [("2026-12-09", 1, 1, 10.5)])

    raw = november.parents[1]
    newest = refresh(settings, postgres_engine, raw_root=raw, nationwide=True, download=download)
    next_manifest = verify_release(settings.release_root / newest["release_id"])
    assert next_manifest["identity"]["coverage_month"] == "2026-11"
    assert next_manifest["counts"]["max_observed_on"] == "2026-12-09"
    assert next_manifest["counts"]["districts"] == 2
    assert newest["release_id"] != initial["release_id"]
    repeat = refresh(settings, postgres_engine, raw_root=raw, nationwide=True, offline=True)
    assert repeat["reused"] and repeat["release_id"] == newest["release_id"]

    with pytest.raises(PublicationError, match="move observations backward"):
        publish_release(postgres_engine, older, settings)
    with pytest.raises(ValueError, match="Restore staged source bundles for 2026-11"):
        november.rename(november.with_suffix(".bak"))
        refresh(settings, postgres_engine, raw_root=raw, nationwide=True, offline=True)
    with pytest.raises(ValueError, match="Use --nationwide"):
        refresh(settings, postgres_engine, raw_root=raw, offline=True)
    with postgres_engine.connect() as connection:
        assert str(connection.scalar(select(active_release.c.release_id))) == newest["release_id"]
        assert (
            connection.scalar(
                select(job_runs.c.status).where(
                    job_runs.c.job_type == "refresh", job_runs.c.status == "failed"
                )
            )
            == "failed"
        )
