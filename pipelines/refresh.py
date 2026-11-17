"""Finite refresh job: download current source, rebuild retained history, publish atomically."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text, update

from bakul_core.config import Settings, malaysia_today
from bakul_core.database import job_runs, make_engine
from bakul_core.logging_config import configure_logging
from bakul_core.publication import begin_job, fail_job, publish_release
from pipelines.download import download_bundle, validate_month
from pipelines.serving_ingest import build_release

REFRESH_LOCK = 2047032220


def refresh(
    settings,
    engine,
    *,
    month=None,
    raw_root=Path("data/raw"),
    offline=False,
    download=download_bundle,
):
    month = month or malaysia_today().strftime("%Y-%m")
    validate_month(month)
    job_id = begin_job(engine, "refresh", None)
    try:
        # Hold a distinct transaction-scoped lock through acquisition and activation.
        # Scheduler-only exclusion does not protect against a manual CLI refresh.
        with engine.begin() as guard:
            if not guard.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": REFRESH_LOCK}
            ):
                raise ValueError("Another serving refresh is already running")
            if not offline:
                download(month, raw_root)
            if not (raw_root / month / "manifest.json").exists():
                raise ValueError("Requested month has no complete source bundle")
            manifests = sorted(
                p for p in raw_root.glob("????-??/manifest.json") if p.parent.name <= month
            )
            release = build_release(manifests, settings)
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
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    engine = make_engine(settings.database_url)
    try:
        print(
            json.dumps(
                refresh(
                    settings, engine, month=args.month, raw_root=args.raw_root, offline=args.offline
                ),
                indent=2,
            )
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
