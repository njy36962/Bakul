import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from statistics import median

import duckdb
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from bakul_bijak.database import active_release, daily_summaries, data_releases
from bakul_bijak.publication import (
    PublicationError,
    publish_release,
    rollback_release,
    validate_candidate,
)
from pipelines import ingest, serving_ingest
from pipelines.download import digest
from pipelines.refresh import refresh
from services.api.app import create_app


@pytest.fixture
def precision_release(release_fixture):
    settings, bundle = release_fixture
    source_manifest = bundle()
    manifest = json.loads(source_manifest.read_text())
    with duckdb.connect() as c:
        for source in manifest["sources"]:
            name = source["dataset"]
            if name == "lookup_item":
                continue
            c.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet(?)", [source["path"]])
            if name == "pricecatcher":
                c.execute("""
                    UPDATE pricecatcher SET price=8.94
                    WHERE premise_code=1 AND date IN ('2026-10-01','2026-10-03');
                    INSERT INTO pricecatcher VALUES
                    ('2026-10-01',3,1,8.95),('2026-10-02',3,1,10.01),
                    ('2026-10-03',3,1,8.95),('2026-10-03',4,1,9.00);
                """)
            else:
                c.execute("""INSERT INTO lookup_premise VALUES
                    (3,'C','C address','Supermarket','Johor','Johor Bahru'),
                    (4,'D','D address','Supermarket','Johor','Johor Bahru')""")
            new_path = source_manifest.parent / f"precision_{name}.parquet"
            c.execute(f"COPY {name} TO ? (FORMAT PARQUET)", [str(new_path)])
            source.update(
                path=str(new_path), sha256=digest(new_path), bytes=new_path.stat().st_size
            )
    source_manifest.write_text(json.dumps(manifest))
    base = ingest.build_release([source_manifest], settings, as_of=date(2026, 11, 12))
    revised = serving_ingest.correct_release(base, settings)
    return settings, source_manifest, base, revised


def test_exact_medians_and_original_release_are_preserved(precision_release):
    settings, source_manifest, base, revised = precision_release
    old = ingest.verify_release(base)
    new = ingest.verify_release(revised)
    original_bytes = (base / "release.json").read_bytes()
    assert base != revised and new["rules_version"] == serving_ingest.RULES_VERSION
    for name, sha in old["artifacts"].items():
        if name != "daily_item_district.parquet":
            assert new["artifacts"][name] == sha
    assert new["sources"] == old["sources"] and new["counts"] == old["counts"]
    assert new["summary_correction"]["changed_daily_medians"] == 2
    assert Decimal(new["summary_correction"]["maximum_absolute_change"]) == Decimal(".005")
    groups = defaultdict(list)
    with duckdb.connect() as c:
        for district, item, day, price in c.execute(
            "SELECT district_id,item_code,date,price FROM read_parquet(?)",
            [str(revised / "published_observations.parquet")],
        ).fetchall():
            groups[district, item, day].append(price)
        actual = c.execute(
            "SELECT * FROM read_parquet(?)", [str(revised / "daily_item_district.parquet")]
        ).fetchall()
        assert all(
            value == median(groups[district, item, day]) and n == len(groups[district, item, day])
            for district, item, day, value, n in actual
        )
        assert [r[3] for r in actual if r[0] == "pilot-district-1"][:3] == [
            Decimal("8.945"),
            Decimal("10.005"),
            Decimal("8.950"),
        ]
    validate_candidate(revised, new)
    assert serving_ingest.correct_release(base, settings) == revised
    assert serving_ingest.correct_release(revised, settings) == revised
    assert (
        serving_ingest.build_release([source_manifest], settings, as_of=date(2026, 11, 12))
        == revised
    )
    assert (base / "release.json").read_bytes() == original_bytes


@pytest.mark.parametrize("damage", ["rounded", "unknown_rule", "inconsistent_rule"])
def test_publication_rejects_wrong_precision_and_rule_versions(precision_release, damage):
    _, _, _, revised = precision_release
    manifest = ingest.verify_release(revised)
    if damage == "rounded":
        with duckdb.connect() as c:
            c.execute(
                "CREATE TABLE d AS SELECT * FROM read_parquet(?)",
                [str(revised / "daily_item_district.parquet")],
            )
            c.execute("UPDATE d SET median_price=round(median_price,2)")
            c.execute(
                "COPY d TO ? (FORMAT PARQUET)", [str(revised / "daily_item_district.parquet")]
            )
        manifest["artifacts"]["daily_item_district.parquet"] = digest(
            revised / "daily_item_district.parquet"
        )
        match = "Daily summaries"
    else:
        manifest["rules_version"] = "unknown" if damage == "unknown_rule" else "pilot-prices-v1"
        match = "rules version"
    with pytest.raises(PublicationError, match=match):
        validate_candidate(revised, manifest)


def test_postgres_api_failure_rollback_and_future_refresh(
    precision_release, postgres_engine, tmp_path
):
    settings, source_manifest, base, revised = precision_release
    publish_release(postgres_engine, base, settings)

    def fail(_):
        raise RuntimeError("precision activation failure")

    with pytest.raises(RuntimeError, match="activation failure"):
        publish_release(postgres_engine, revised, settings, after_load=fail)
    with postgres_engine.connect() as c:
        assert c.scalar(select(active_release.c.release_id)) == base.name
    result = publish_release(postgres_engine, revised, settings)
    assert result["diff"] == dict(previous_release_id=base.name, added=0, removed=0, repriced=0)
    with postgres_engine.connect() as c:
        assert c.scalar(
            select(daily_summaries.c.median_price).where(
                daily_summaries.c.release_id == revised.name,
                daily_summaries.c.district_id == "pilot-district-1",
                daily_summaries.c.date == date(2026, 10, 1),
            )
        ) == Decimal("8.945")
        activated = c.scalar(select(active_release.c.activated_at))
    assert publish_release(postgres_engine, revised, settings)["reused"]
    with postgres_engine.connect() as c:
        assert c.scalar(select(active_release.c.activated_at)) == activated
    with TestClient(
        create_app(settings, engine=postgres_engine, today=lambda: date(2026, 10, 12))
    ) as client:
        params = dict(district="pilot-district-1", start="2026-10-01", end="2026-10-10")
        current = client.get("/api/v1/items/1/history", params=params)
        assert current.status_code == 200
        data = current.json()
        assert data["rules_version"] == serving_ingest.RULES_VERSION
        assert [p["median_price"] for p in data["points"]][:3] == ["8.945", "10.005", "8.950"]
        assert data["points"][-1]["median_price"] is None
        old = client.get(
            "/api/v1/items/1/history", params=params | dict(release_id=base.name)
        ).json()
        assert old["points"][0]["median_price"] != "8.945"
    rollback_release(postgres_engine, base.name)
    raw_root = tmp_path / "refresh-raw"
    (raw_root / "2026-10").mkdir(parents=True)
    (raw_root / "2026-10" / "manifest.json").write_bytes(source_manifest.read_bytes())
    fresh = refresh(settings, postgres_engine, month="2026-10", raw_root=raw_root, offline=True)
    assert fresh["release_id"] == revised.name
    with postgres_engine.connect() as c:
        assert c.scalar(select(active_release.c.release_id)) == revised.name
        assert len(c.execute(select(data_releases.c.id)).all()) == 2
