"""Atomic PostgreSQL release publication, revision diffs and retained-release rollback."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

import duckdb
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from bakul_bijak.config import Settings
from bakul_bijak.database import (
    active_release,
    daily_summaries,
    data_releases,
    districts,
    items,
    job_runs,
    observations,
    premises,
    source_snapshots,
)
from pipelines.ingest import verify_release

LOG = logging.getLogger("bakul.publication")
PUBLICATION_LOCK = 2047032218
NATIONWIDE_STAGING_DATABASE = "bakul_nationwide_staging"
NATIONWIDE_STAGING_RULE = "nationwide-staging-v1"


class PublicationError(ValueError):
    pass


def require_nationwide_staging_database(connection):
    if connection.scalar(text("SELECT current_database()")) != NATIONWIDE_STAGING_DATABASE:
        raise PublicationError(
            f"Nationwide staging requires database {NATIONWIDE_STAGING_DATABASE}"
        )


def lock_publication(connection):
    if not connection.execute(
        text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": PUBLICATION_LOCK}
    ).scalar_one():
        raise PublicationError("Another release publication is already running")


def snapshot_id(source: dict) -> str:
    return str(
        uuid5(NAMESPACE_URL, f"bakul:{source['dataset']}:{source['month']}:{source['sha256']}")
    )


def parquet_rows(root: Path, name: str):
    with duckdb.connect() as connection:
        result = connection.execute(
            "SELECT * FROM read_parquet(?)", [str(root / f"{name}.parquet")]
        )
        columns = [column[0] for column in result.description]
        while batch := result.fetchmany(2000):
            yield [dict(zip(columns, row, strict=True)) for row in batch]


def put_parquet(connection, table, root: Path, name: str, release_id: str, transform=None):
    for batch in parquet_rows(root, name):
        if transform:
            batch = [transform(row) for row in batch]
        connection.execute(insert(table), [{"release_id": release_id, **row} for row in batch])


def validate_candidate(root: Path, manifest: dict):
    rule = manifest["rules_version"]
    median_expression = {
        "pilot-prices-v1": "median(price)::DECIMAL(14,3)",
        "pilot-prices-v2-half-sen": "median(price::DECIMAL(14,3))::DECIMAL(14,3)",
        NATIONWIDE_STAGING_RULE: "median(price::DECIMAL(14,3))::DECIMAL(14,3)",
    }.get(rule)
    if median_expression is None or manifest["identity"]["rules_version"] != rule:
        raise PublicationError("Unsupported or inconsistent release rules version")
    required = {
        f"{name}.parquet"
        for name in [
            "published_observations",
            "release_items",
            "release_districts",
            "release_premises",
            "daily_item_district",
        ]
    }
    if not required.issubset(manifest["artifacts"]):
        raise PublicationError("Release is missing a required publication artifact")
    with duckdb.connect() as c:
        c.execute(
            "CREATE TABLE p AS SELECT * FROM read_parquet(?)",
            [str(root / "published_observations.parquet")],
        )
        count, distinct_keys, invalid = c.execute("""
            SELECT count(*),count(DISTINCT (date,premise_code,item_code)),
                count(*) FILTER (WHERE date IS NULL OR premise_code IS NULL OR item_code IS NULL
                    OR price IS NULL OR price<=0 OR NOT isfinite(price)) FROM p
        """).fetchone()
        if not count or count != distinct_keys or invalid:
            raise PublicationError(
                "Release has empty observations, duplicate keys or invalid values"
            )
        if count != manifest["counts"]["published_observations"]:
            raise PublicationError("Release observation count differs from its manifest")
        # These comparisons detect damaged summaries before the active pointer can change.
        c.execute(
            "CREATE TABLE summaries AS SELECT * FROM read_parquet(?)",
            [str(root / "daily_item_district.parquet")],
        )
        differences = c.execute(f"""
            WITH actual AS (
                SELECT district_id,item_code,date,{median_expression} median_price,
                       count(*) premise_count FROM p GROUP BY ALL
            )
            SELECT count(*) FROM (
                (SELECT * FROM actual EXCEPT SELECT * FROM summaries)
                UNION ALL (SELECT * FROM summaries EXCEPT SELECT * FROM actual)
            )
        """).fetchone()[0]
        if differences:
            raise PublicationError("Daily summaries do not match candidate observations")


def revision_diff(connection, previous: str | None, current: str) -> dict:
    if previous is None:
        return {
            "previous_release_id": None,
            "added": connection.execute(
                select(data_releases.c.row_count).where(data_releases.c.id == current)
            ).scalar_one(),
            "removed": 0,
            "repriced": 0,
        }
    result = (
        connection.execute(
            text("""
        WITH old AS (SELECT * FROM price_observations WHERE release_id=:old),
             new AS (SELECT * FROM price_observations WHERE release_id=:new)
        SELECT count(*) FILTER (WHERE old.date IS NULL) added,
               count(*) FILTER (WHERE new.date IS NULL) removed,
               count(*) FILTER (WHERE old.price<>new.price) repriced
        FROM old FULL JOIN new USING(date,premise_code,item_code)
    """),
            {"old": previous, "new": current},
        )
        .mappings()
        .one()
    )
    return {"previous_release_id": previous, **dict(result)}


def check_retention(connection, previous: str | None, current: str, fraction: float):
    if previous is None or previous == current:
        return
    losses = connection.execute(
        text("""
        WITH old AS (
            SELECT date_trunc('month',o.date) month_start,p.district_id,o.item_code,count(*) n
            FROM price_observations o JOIN premises p USING(release_id,premise_code)
            WHERE o.release_id=:old GROUP BY 1,2,3
        ), new AS (
            SELECT date_trunc('month',o.date) month_start,p.district_id,o.item_code,count(*) n
            FROM price_observations o JOIN premises p USING(release_id,premise_code)
            WHERE o.release_id=:new GROUP BY 1,2,3
        )
        SELECT count(*) FROM old LEFT JOIN new USING(month_start,district_id,item_code)
        WHERE coalesce(new.n,0) < old.n * :fraction
    """),
        {"old": previous, "new": current, "fraction": fraction},
    ).scalar_one()
    if losses:
        raise PublicationError(
            f"Unexpected coverage reduction in {losses} month/district/item groups"
        )


def begin_job(engine, job_type: str, candidate_id: str | None) -> str:
    job_id = str(uuid4())
    with engine.begin() as connection:
        connection.execute(
            insert(job_runs).values(
                id=job_id,
                job_type=job_type,
                status="running",
                started_at=datetime.now(UTC),
                candidate_id=candidate_id,
                details={},
            )
        )
    return job_id


def fail_job(engine, job_id: str, error: Exception):
    with engine.begin() as connection:
        connection.execute(
            update(job_runs)
            .where(job_runs.c.id == job_id)
            .values(
                status="failed",
                finished_at=datetime.now(UTC),
                reason=type(error).__name__
                + ": "
                + (
                    str(error)[:1000]
                    if isinstance(error, ValueError)
                    else "Publication transaction failed"
                ),
            )
        )
    LOG.exception("publication_failed", extra={"job_id": job_id})


def publish_release(engine, root: Path, settings: Settings, *, after_load=None) -> dict:
    """The hook is for failure-injection tests; no HTTP route exposes publication."""
    job_id = begin_job(engine, "publish", None)
    try:
        manifest = verify_release(root)
        release_id = manifest["release_id"]
        with engine.begin() as connection:
            connection.execute(
                update(job_runs).where(job_runs.c.id == job_id).values(candidate_id=release_id)
            )
        validate_candidate(root, manifest)
        with engine.begin() as connection:
            if manifest["rules_version"] == NATIONWIDE_STAGING_RULE:
                require_nationwide_staging_database(connection)
            lock_publication(connection)
            current = connection.execute(select(active_release.c.release_id)).scalar_one_or_none()
            if current is not None and manifest["rules_version"] == NATIONWIDE_STAGING_RULE:
                current_date = connection.scalar(
                    select(data_releases.c.max_observed_on).where(data_releases.c.id == current)
                )
                if date.fromisoformat(manifest["counts"]["max_observed_on"]) < current_date:
                    raise PublicationError(
                        "Nationwide publication would move observations backward"
                    )
            exists = connection.execute(
                select(data_releases.c.id).where(data_releases.c.id == release_id)
            ).scalar_one_or_none()
            if not exists:
                now = datetime.now(UTC)
                connection.execute(
                    insert(data_releases).values(
                        id=release_id,
                        status="published",
                        rules_version=manifest["rules_version"],
                        created_at=datetime.fromisoformat(manifest["created_at_utc"]),
                        published_at=now,
                        min_observed_on=date.fromisoformat(manifest["counts"]["min_observed_on"]),
                        max_observed_on=date.fromisoformat(manifest["counts"]["max_observed_on"]),
                        row_count=manifest["counts"]["published_observations"],
                        manifest=manifest,
                        change_summary={},
                    )
                )
                for source in manifest["sources"]:
                    connection.execute(
                        pg_insert(source_snapshots)
                        .values(
                            id=snapshot_id(source),
                            dataset=source["dataset"],
                            month=source["month"],
                            sha256=source["sha256"],
                            url=source["url"],
                            bytes=source["bytes"],
                            retrieved_at=datetime.fromisoformat(source["retrieved_at_utc"]),
                            storage_path=source["path"],
                        )
                        .on_conflict_do_nothing()
                    )
                put_parquet(connection, items, root, "release_items", release_id)
                put_parquet(
                    connection,
                    districts,
                    root,
                    "release_districts",
                    release_id,
                    lambda r: {
                        "district_id": r["id"],
                        "state": r["state"],
                        "district": r["district"],
                    },
                )
                put_parquet(
                    connection,
                    premises,
                    root,
                    "release_premises",
                    release_id,
                    lambda r: {
                        k: r[k]
                        for k in [
                            "premise_code",
                            "premise",
                            "address",
                            "premise_type",
                            "district_id",
                        ]
                    },
                )
                snapshot_by_hash = {
                    s["sha256"]: snapshot_id(s)
                    for s in manifest["sources"]
                    if s["dataset"] == "pricecatcher"
                }

                def observation_row(row):
                    return {k: row[k] for k in ["date", "premise_code", "item_code", "price"]} | {
                        "snapshot_id": snapshot_by_hash[row["snapshot_sha256"]]
                    }

                put_parquet(
                    connection,
                    observations,
                    root,
                    "published_observations",
                    release_id,
                    observation_row,
                )
                put_parquet(connection, daily_summaries, root, "daily_item_district", release_id)
                if current is not None and manifest["rules_version"] == NATIONWIDE_STAGING_RULE:
                    # The new release is still uncommitted. Without fresh statistics the
                    # planner estimates one new row for the retention join and nests scans.
                    connection.execute(text("ANALYZE premises, price_observations"))
                if after_load:
                    after_load(connection)
            check_retention(connection, current, release_id, settings.minimum_retained_fraction)
            diff = revision_diff(connection, current, release_id)
            if not exists:
                connection.execute(
                    update(data_releases)
                    .where(data_releases.c.id == release_id)
                    .values(change_summary=diff)
                )
            if current != release_id:
                statement = pg_insert(active_release).values(
                    singleton=1, release_id=release_id, activated_at=datetime.now(UTC)
                )
                connection.execute(
                    statement.on_conflict_do_update(
                        index_elements=[active_release.c.singleton],
                        set_={
                            "release_id": release_id,
                            "activated_at": statement.excluded.activated_at,
                        },
                    )
                )
            connection.execute(
                update(job_runs)
                .where(job_runs.c.id == job_id)
                .values(
                    candidate_id=release_id,
                    status="succeeded",
                    finished_at=datetime.now(UTC),
                    details={"reused": bool(exists), "diff": diff},
                )
            )
        return {"job_id": job_id, "release_id": release_id, "reused": bool(exists), "diff": diff}
    except Exception as error:
        fail_job(engine, job_id, error)
        raise


def rollback_release(engine, release_id: str) -> dict:
    job_id = begin_job(engine, "rollback", release_id)
    try:
        with engine.begin() as connection:
            lock_publication(connection)
            if not connection.execute(
                select(data_releases.c.id).where(data_releases.c.id == release_id)
            ).scalar_one_or_none():
                raise PublicationError("Rollback target is not a retained published release")
            previous = connection.execute(select(active_release.c.release_id)).scalar_one_or_none()
            connection.execute(delete(active_release))
            connection.execute(
                insert(active_release).values(
                    singleton=1, release_id=release_id, activated_at=datetime.now(UTC)
                )
            )
            connection.execute(
                update(job_runs)
                .where(job_runs.c.id == job_id)
                .values(
                    status="succeeded",
                    finished_at=datetime.now(UTC),
                    details={"previous_release_id": previous},
                )
            )
        return {"job_id": job_id, "release_id": release_id, "previous_release_id": previous}
    except Exception as error:
        fail_job(engine, job_id, error)
        raise
