from datetime import date

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.exc import DataError, IntegrityError

from bakul_bijak.database import active_release, data_releases, job_runs, observations
from bakul_bijak.publication import (
    PUBLICATION_LOCK,
    PublicationError,
    publish_release,
    rollback_release,
)
from pipelines.ingest import build_release


def releases(fixture):
    settings, bundle = fixture
    first = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    revised = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    return settings, first, revised


def test_real_migration_round_trip_and_no_drift(postgres_engine):
    cfg = Config("alembic.ini")
    with postgres_engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.check(cfg)
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
        command.check(cfg)


def test_publication_is_idempotent_and_source_revision_has_diff(postgres_engine, release_fixture):
    settings, first, revised = releases(release_fixture)
    result = publish_release(postgres_engine, first, settings)
    again = publish_release(postgres_engine, first, settings)
    assert not result["reused"] and again["reused"]
    with postgres_engine.connect() as c:
        assert c.execute(select(func.count()).select_from(data_releases)).scalar_one() == 1
        assert c.execute(select(func.count()).select_from(observations)).scalar_one() == 16
        activated = c.execute(select(active_release.c.activated_at)).scalar_one()
    publish_release(postgres_engine, first, settings)
    with postgres_engine.connect() as c:
        assert c.execute(select(active_release.c.activated_at)).scalar_one() == activated
    changed = publish_release(postgres_engine, revised, settings)
    assert changed["diff"] == {
        "previous_release_id": first.name,
        "added": 0,
        "removed": 0,
        "repriced": 2,
    }


def test_failed_candidate_keeps_active_release_and_can_retry(postgres_engine, release_fixture):
    settings, first, revised = releases(release_fixture)
    publish_release(postgres_engine, first, settings)

    def crash(_):
        raise RuntimeError("injected failure before activation")

    with pytest.raises(RuntimeError, match="injected failure"):
        publish_release(postgres_engine, revised, settings, after_load=crash)
    with postgres_engine.connect() as c:
        assert c.execute(select(active_release.c.release_id)).scalar_one() == first.name
        assert c.execute(select(func.count()).select_from(data_releases)).scalar_one() == 1
        failure = c.execute(select(job_runs).where(job_runs.c.status == "failed")).mappings().one()
        assert failure["candidate_id"] == revised.name
        assert failure["finished_at"] is not None
    assert not publish_release(postgres_engine, revised, settings)["reused"]


def test_rollback_restores_retained_release_without_deleting_revision(
    postgres_engine, release_fixture
):
    settings, first, revised = releases(release_fixture)
    publish_release(postgres_engine, first, settings)
    publish_release(postgres_engine, revised, settings)
    result = rollback_release(postgres_engine, first.name)
    assert result["previous_release_id"] == revised.name
    with postgres_engine.connect() as c:
        assert c.execute(select(active_release.c.release_id)).scalar_one() == first.name
        assert c.execute(select(func.count()).select_from(data_releases)).scalar_one() == 2


def test_missing_history_cannot_replace_complete_release(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    both = build_release([bundle("2026-10"), bundle("2026-11")], settings, as_of=date(2026, 11, 12))
    only = build_release([bundle("2026-11")], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, both, settings)
    with pytest.raises(PublicationError, match="coverage reduction"):
        publish_release(postgres_engine, only, settings)
    with postgres_engine.connect() as c:
        assert c.execute(select(active_release.c.release_id)).scalar_one() == both.name


def test_concurrent_publication_lock_rejects_competing_job(postgres_engine, release_fixture):
    settings, first, _ = releases(release_fixture)
    with postgres_engine.begin() as holder:
        holder.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PUBLICATION_LOCK})
        with pytest.raises(PublicationError, match="already running"):
            publish_release(postgres_engine, first, settings)
    assert publish_release(postgres_engine, first, settings)["release_id"] == first.name


@pytest.mark.parametrize("invalid", ["0", "-1", "'NaN'", "'Infinity'"])
def test_database_rejects_invalid_money(postgres_engine, release_fixture, invalid):
    settings, first, _ = releases(release_fixture)
    publish_release(postgres_engine, first, settings)
    with pytest.raises((IntegrityError, DataError)):
        with postgres_engine.begin() as c:
            c.execute(text(f"UPDATE price_observations SET price={invalid}"))
