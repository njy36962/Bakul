from datetime import date

import pytest
from sqlalchemy import select

from bakul_core.database import active_release, job_runs
from bakul_core.publication import publish_release
from pipelines.ingest import build_release
from pipelines.refresh import refresh


def test_failed_source_refresh_does_not_touch_active_release(
    postgres_engine, release_fixture, tmp_path
):
    settings, bundle = release_fixture
    path = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, path, settings)

    def fail_download(month, root):
        raise OSError("injected download failure")

    with pytest.raises(OSError, match="download failure"):
        refresh(
            settings, postgres_engine, month="2026-11", raw_root=tmp_path, download=fail_download
        )
    with postgres_engine.connect() as c:
        assert c.execute(select(active_release.c.release_id)).scalar_one() == path.name
        failed = (
            c.execute(select(job_runs).where(job_runs.c.job_type == "refresh")).mappings().one()
        )
        assert failed["status"] == "failed" and failed["finished_at"] is not None
