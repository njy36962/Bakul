"""Finite refresh job: download current source, rebuild retained history, publish atomically."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, text, update
from sqlalchemy.engine import make_url

from bakul_bijak.config import Settings, malaysia_today
from bakul_bijak.database import active_release, data_releases, job_runs, make_engine
from bakul_bijak.logging_config import configure_logging
from bakul_bijak.publication import (
    NATIONWIDE_STAGING_DATABASE,
    NATIONWIDE_STAGING_RULE,
    begin_job,
    fail_job,
    publish_release,
    require_nationwide_staging_database,
)
from pipelines.download import download_bundle, validate_month
from pipelines.nationwide_stage import build_release as build_nationwide_release
from pipelines.serving_ingest import build_release

REFRESH_LOCK = 2047032220
NATIONWIDE_ROOT = Path("data/nationwide-staging")


def nationwide_settings(settings):
    url = make_url(settings.database_url)
    if url.host in ("127.0.0.1", "localhost") and url.port == 55432 and url.database == "bakul":
        url = url.set(database=NATIONWIDE_STAGING_DATABASE)
    return settings.model_copy(
        update={
            "database_url": url.render_as_string(hide_password=False),
            "release_root": NATIONWIDE_ROOT / "releases",
        }
    )


def refresh(
    settings,
    engine,
    *,
    month=None,
    raw_root=None,
    offline=False,
    nationwide=False,
    download=download_bundle,
):
    today = malaysia_today()
    month = month or today.strftime("%Y-%m")
    validate_month(month)
    raw_root = raw_root or (NATIONWIDE_ROOT / "raw" if nationwide else Path("data/raw"))
    with engine.connect() as connection:
        if nationwide:
            require_nationwide_staging_database(connection)
        elif connection.scalar(text("SELECT current_database()")) == NATIONWIDE_STAGING_DATABASE:
            raise ValueError("Use --nationwide to refresh the dedicated staging database")
    job_id = begin_job(engine, "refresh", None)
    try:
        # Hold a distinct transaction-scoped lock through acquisition and activation.
        # Scheduler-only exclusion does not protect against a manual CLI refresh.
        with engine.begin() as guard:
            if not guard.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": REFRESH_LOCK}
            ):
                raise ValueError("Another serving refresh is already running")
            coverage_month = month
            if nationwide:
                active = guard.execute(
                    select(data_releases.c.rules_version, data_releases.c.manifest).join(
                        active_release, data_releases.c.id == active_release.c.release_id
                    )
                ).one_or_none()
                if active:
                    if active.rules_version != NATIONWIDE_STAGING_RULE:
                        raise ValueError("The active release is not a nationwide staging release")
                    coverage_month = active.manifest["identity"]["coverage_month"]
                    retained_months = {
                        source["month"]
                        for source in active.manifest["sources"]
                        if source["dataset"] == "pricecatcher"
                    }
                    missing = sorted(
                        retained
                        for retained in retained_months
                        if not (raw_root / retained / "manifest.json").is_file()
                        and (retained != month or offline)
                    )
                    if missing:
                        raise ValueError(f"Restore staged source bundles for {', '.join(missing)}")
                    if month < max(retained_months):
                        raise ValueError("Cannot refresh an older month than the active release")
            if not offline:
                download(month, raw_root)
            if not (raw_root / month / "manifest.json").exists():
                raise ValueError("Requested month has no complete source bundle")
            manifests = sorted(
                p for p in raw_root.glob("????-??/manifest.json") if p.parent.name <= month
            )
            release = (
                build_nationwide_release(manifests, settings, coverage_month, as_of=today)
                if nationwide
                else build_release(manifests, settings)
            )
            result = publish_release(engine, release, settings)
            with engine.begin() as connection:
                connection.execute(
                    update(job_runs)
                    .where(job_runs.c.id == job_id)
                    .values(
                        status="succeeded",
                        finished_at=datetime.now(UTC),
                        candidate_id=release.name,
                        details={
                            "publication_job_id": result["job_id"],
                            "reused": result["reused"],
                        },
                    )
                )
        return {"refresh_job_id": job_id, **result}
    except Exception as error:
        fail_job(engine, job_id, error)
        raise


def main():
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", default=None)
    parser.add_argument("--raw-root", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--nationwide", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    if args.nationwide:
        settings = nationwide_settings(settings)
    engine = make_engine(settings.database_url)
    try:
        print(
            json.dumps(
                refresh(
                    settings,
                    engine,
                    month=args.month,
                    raw_root=args.raw_root,
                    offline=args.offline,
                    nationwide=args.nationwide,
                ),
                indent=2,
            )
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
