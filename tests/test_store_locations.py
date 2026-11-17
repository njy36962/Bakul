import hashlib
import json
from datetime import date, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError

from bakul_core import store_locations as locations
from bakul_core.config import malaysia_today
from bakul_core.database import (
    active_release,
    observations,
    premise_location_reviews,
    premises,
)
from bakul_core.publication import publish_release
from pipelines.ingest import build_release


def review(release="00000000-0000-4000-8000-000000000001", **changes):
    return (
        dict(
            premise_code=1,
            reviewed_release_id=release,
            expected_premise="A",
            expected_address="A address",
            expected_district_id="pilot-district-1",
            status="verified",
            latitude="1.500000",
            longitude="103.700000",
            precision="building",
            source_name="Synthetic source",
            source_url="https://example.test/branch",
            evidence_sha256=hashlib.sha256(b"synthetic evidence").hexdigest(),
            reviewed_by="Synthetic reviewer",
            reviewed_on=str(malaysia_today()),
            review_note="Exact synthetic branch reviewed",
        )
        | changes
    )


@pytest.mark.parametrize(
    "changes",
    [
        dict(latitude="NaN"),
        dict(latitude="Infinity"),
        dict(latitude="103.7", longitude="1.5"),
        dict(latitude="1.1234567"),
        dict(longitude=None),
        dict(reviewed_by=None),
        dict(reviewed_on=str(malaysia_today() + timedelta(days=1))),
        dict(precision="postcode"),
        dict(source_url="javascript:alert(1)"),
        dict(source_url="https://user:password@example.test"),
        dict(evidence_sha256=None),
        dict(expected_address=None),
        dict(review_note=" "),
        dict(premise_code=True),
    ],
)
def test_invalid_or_unreviewed_coordinates_cannot_be_verified(changes):
    with pytest.raises(ValidationError):
        locations.LocationReview.model_validate(review(**changes))


@pytest.fixture
def setup_locations(postgres_engine, release_fixture, tmp_path):
    settings, bundle = release_fixture
    release = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, release, settings)
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    sha = hashlib.sha256(b"synthetic evidence").hexdigest()
    (evidence / sha).write_bytes(b"synthetic evidence")
    path = tmp_path / "locations.json"

    def save(*reviews):
        path.write_text(
            json.dumps(dict(version=1, kind="premise_location_reviews", reviews=reviews))
        )
        return path

    return postgres_engine, release, evidence, save


def test_import_is_idempotent_and_queue_cannot_be_imported(setup_locations):
    engine, release, evidence, save = setup_locations
    item = review(release.name)
    path = save(item)
    assert locations.import_reviews(engine, path, evidence) == dict(
        added_reviews=1, reused_reviews=0
    )
    assert locations.import_reviews(engine, path, evidence) == dict(
        added_reviews=0, reused_reviews=1
    )
    with engine.connect() as c:
        usable = locations.read_locations(c, release.name, [1, 2])
        assert set(usable) == {1} and str(usable[1]["latitude"]) == "1.500000"
        queue = locations.export_queue(c, release.name)
        assert queue["counts"] == dict(verified=1, unreviewed=1)
        assert len(queue["branches"]) == 2
        assert locations.read_locations(c, release.name, []) == {}
        assert c.scalar(select(func.count()).select_from(premise_location_reviews)) == 1
    with pytest.raises(ValidationError):
        locations.LocationManifest.model_validate(queue)
    with pytest.raises(ValidationError, match="Duplicate premise"):
        locations.LocationManifest.model_validate(
            dict(version=1, kind="premise_location_reviews", reviews=[item, item])
        )
    pending = review(
        release.name,
        premise_code=2,
        expected_premise="B",
        expected_address="B address",
        expected_district_id="pilot-district-2",
        status="pending",
        precision="street",
    )
    locations.import_reviews(engine, save(pending), evidence)
    with engine.connect() as c:
        assert set(locations.read_locations(c, release.name, [1, 2])) == {1}
        assert locations.location_states(c, release.name)[2]["status"] == "pending"


def test_invalid_batch_missing_evidence_and_lock_leave_no_partial_import(setup_locations):
    engine, release, evidence, save = setup_locations
    good = review(release.name)
    bad = review(release.name, premise_code=2, expected_address="Wrong address")
    with pytest.raises(ValueError, match="reviewed identity"):
        locations.import_reviews(engine, save(good, bad), evidence)
    with pytest.raises(ValueError, match="evidence"):
        locations.import_reviews(engine, save(good), evidence / "missing")
    with engine.begin() as c:
        c.exec_driver_sql(f"SELECT pg_advisory_xact_lock({locations.IMPORT_LOCK})")
        with pytest.raises(ValueError, match="import is running"):
            locations.import_reviews(engine, save(good), evidence)
    with engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(premise_location_reviews)) == 0
        assert c.scalar(select(active_release.c.release_id)) == release.name
        assert c.scalar(select(func.count()).select_from(observations)) == 16


def test_explicit_supersession_revokes_and_stale_replay_cannot_restore(setup_locations):
    engine, release, evidence, save = setup_locations
    original = review(release.name)
    locations.import_reviews(engine, save(original), evidence)
    first = locations.LocationReview.model_validate(original).review_id
    rejected = original | dict(
        status="rejected", supersedes_review_id=first, review_note="Wrong entrance; revoked"
    )
    locations.import_reviews(engine, save(rejected), evidence)
    with engine.connect() as c:
        assert not locations.read_locations(c, release.name, [1])
        assert locations.location_states(c, release.name)[1]["status"] == "rejected"
    with pytest.raises(ValueError, match="reactivated"):
        locations.import_reviews(engine, save(original), evidence)
    with pytest.raises(ValueError, match="stale"):
        locations.import_reviews(
            engine, save(original | dict(review_note="An older competing correction")), evidence
        )
    with engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(premise_location_reviews)) == 2


def test_expiry_identity_change_and_damaged_metadata_fail_closed(setup_locations):
    engine, release, evidence, save = setup_locations
    item = review(release.name)
    locations.import_reviews(engine, save(item), evidence)
    with engine.connect() as c:
        assert locations.read_locations(
            c, release.name, [1], today=malaysia_today() + timedelta(days=180)
        )
        assert (
            locations.location_states(
                c, release.name, today=malaysia_today() + timedelta(days=181)
            )[1]["status"]
            == "expired"
        )
    # Release-scoped identity guard: moving a branch cannot inherit the old point.
    with engine.begin() as c:
        c.execute(
            update(premises).where(premises.c.premise_code == 1).values(address="Changed address")
        )
    with engine.connect() as c:
        assert locations.location_states(c, release.name)[1]["status"] == "identity_changed"
        assert not locations.read_locations(c, release.name, [1])
    with engine.begin() as c:
        c.execute(update(premises).where(premises.c.premise_code == 1).values(address="A address"))
        c.execute(update(premise_location_reviews).values(record={"bad": "payload"}))
    with engine.connect() as c:
        assert locations.location_states(c, release.name)[1]["status"] == "invalid_review"
        assert not locations.read_locations(c, release.name, [1])


def test_cross_release_identity_guards(setup_locations, release_fixture):
    engine, release, evidence, save = setup_locations
    settings, bundle = release_fixture
    locations.import_reviews(engine, save(review(release.name)), evidence)
    newer = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    publish_release(engine, newer, settings)
    with engine.connect() as c:
        assert locations.read_locations(c, newer.name, [1])
    with engine.begin() as c:
        c.execute(
            update(premises)
            .where(premises.c.release_id == newer.name, premises.c.premise_code == 1)
            .values(address="A new branch address")
        )
    with engine.connect() as c:
        assert locations.read_locations(c, release.name, [1])
        assert not locations.read_locations(c, newer.name, [1])


@pytest.mark.parametrize(
    "coordinates", [dict(latitude=1.5, longitude=None), dict(latitude=103, longitude=1.5)]
)
def test_database_blocks_invalid_coordinate_pairs(setup_locations, coordinates):
    engine, release, _, _ = setup_locations
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(
            insert(premise_location_reviews).values(
                id=str(uuid4()),
                premise_code=1,
                reviewed_release_id=release.name,
                status="pending",
                record={},
                imported_at="2026-11-17T00:00:00+00:00",
                **coordinates,
            )
        )


def test_location_migration_round_trip_preserves_price_release(setup_locations):
    engine, release, _, _ = setup_locations
    cfg = Config("alembic.ini")
    with engine.begin() as c:
        cfg.attributes["connection"] = c
        command.check(cfg)
        command.downgrade(cfg, "0003")
        assert c.scalar(select(active_release.c.release_id)) == release.name
        assert c.scalar(select(func.count()).select_from(observations)) == 16
        command.upgrade(cfg, "head")
        command.check(cfg)
    with engine.connect() as c:
        assert locations.export_queue(c, release.name)["counts"] == dict(unreviewed=2)
