from __future__ import annotations

import json
import os
from uuid import uuid4

import duckdb
import pytest
import yaml
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url

from bakul_bijak.config import Settings
from pipelines.download import digest


@pytest.fixture
def release_fixture(tmp_path):
    pilot = {
        "version": 1,
        "items": [{"item_code": 1, "item": "Chicken", "unit": "1kg", "item_category": "AYAM"}],
        "districts": [
            {"id": "pilot-district-1", "state": "Johor", "district": "Johor Bahru"},
            {"id": "pilot-district-2", "state": "Perak", "district": "Kinta"},
        ],
        "rules": {"forecast_enabled": False},
    }
    pilot_path = tmp_path / "pilot.yaml"
    pilot_path.write_text(yaml.safe_dump(pilot), encoding="utf-8")
    settings = Settings(
        pilot_path=pilot_path,
        release_root=tmp_path / "releases",
        review_path=tmp_path / "reviews.csv",
        max_quarantine_fraction=0.5,
    )

    def bundle(month="2026-10", *, revised_price=10.0, special=None):
        root = tmp_path / month / str(revised_price)
        root.mkdir(parents=True, exist_ok=True)
        c = duckdb.connect()
        c.execute("""
            CREATE TABLE pricecatcher (
                date DATE,premise_code BIGINT,item_code BIGINT,price DOUBLE);
            CREATE TABLE lookup_item (
                item_code BIGINT,item VARCHAR,unit VARCHAR,
                item_group VARCHAR,item_category VARCHAR);
            INSERT INTO lookup_item VALUES (1,'Chicken','1kg','Fresh','AYAM');
            CREATE TABLE lookup_premise (
                premise_code BIGINT,premise VARCHAR,address VARCHAR,premise_type VARCHAR,
                state VARCHAR,district VARCHAR);
            INSERT INTO lookup_premise VALUES
                (1,'A','A address','Supermarket','Johor','Johor Bahru'),
                (2,'B','B address','Supermarket','Perak','Kinta');
        """)
        records = [
            (f"{month}-{day:02}", premise, 1, revised_price if day == 2 else 10)
            for day in range(1, 9)
            for premise in (1, 2)
        ]
        if special:
            records += special
        c.executemany("INSERT INTO pricecatcher VALUES (?,?,?,?)", records)
        sources = []
        for name in ["pricecatcher", "lookup_item", "lookup_premise"]:
            path = root / f"{name}.parquet"
            c.execute(f"COPY {name} TO ? (FORMAT PARQUET)", [path.as_posix()])
            sources.append(
                {
                    "dataset": name,
                    "month": month,
                    "url": f"https://example.test/{name}",
                    "sha256": digest(path),
                    "bytes": path.stat().st_size,
                    "retrieved_at_utc": "2026-11-12T00:00:00+00:00",
                    "path": str(path),
                }
            )
        c.close()
        manifest = root / "manifest.json"
        manifest.write_text(json.dumps({"month": month, "sources": sources}), encoding="utf-8")
        return manifest

    return settings, bundle


@pytest.fixture
def postgres_engine():
    from bakul_bijak.database import make_engine

    url = os.environ.get("BAKUL_BIJAK_TEST_DATABASE_URL") or os.environ.get(
        "BAKUL_TEST_DATABASE_URL"
    )
    if not url:
        pytest.skip("Set BAKUL_BIJAK_TEST_DATABASE_URL for real PostgreSQL integration checks")
    schema = "bakul_bijak_test_" + uuid4().hex
    admin = make_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = make_url(url).update_query_dict({"options": f"-csearch_path={schema}"})
    engine = make_engine(scoped_url.render_as_string(hide_password=False))
    try:
        cfg = Config("alembic.ini")
        with engine.begin() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            # The test created this unique schema; the development release tables are untouched.
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
