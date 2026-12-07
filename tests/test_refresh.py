import json
from datetime import date

import pytest
from sqlalchemy import select, text

from bakul_bijak.database import active_release, job_runs
from bakul_bijak.publication import publish_release
from pipelines.ingest import build_release
from pipelines.refresh import REFRESH_LOCK, refresh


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
    # A retry must be able to acquire the whole-refresh lock after failure.
    with postgres_engine.begin() as c:
        assert c.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": REFRESH_LOCK})


def test_overlapping_refresh_refused_before_download(postgres_engine, release_fixture, tmp_path):
    settings, bundle = release_fixture
    path = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, path, settings)
    calls = []
    with postgres_engine.begin() as holder:
        holder.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": REFRESH_LOCK})
        with pytest.raises(ValueError, match="Another serving refresh"):
            refresh(
                settings,
                postgres_engine,
                month="2026-11",
                raw_root=tmp_path,
                download=lambda *args: calls.append(args),
            )
    assert calls == []
    with postgres_engine.connect() as c:
        assert c.scalar(select(active_release.c.release_id)) == path.name
        attempt = (
            c.execute(select(job_runs).where(job_runs.c.job_type == "refresh")).mappings().one()
        )
        assert attempt["status"] == "failed" and "already running" in attempt["reason"]


def test_refresh_retry_and_idempotence_retain_history(postgres_engine, release_fixture, tmp_path):
    settings, bundle = release_fixture
    raw = tmp_path / "retained"
    for month in ["2026-10", "2026-11"]:
        directory = raw / month
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_bytes(bundle(month).read_bytes())

    def fail_download(*_):
        raise OSError("network unavailable")

    with pytest.raises(OSError):
        refresh(
            settings,
            postgres_engine,
            month="2026-11",
            raw_root=raw,
            download=fail_download,
        )
    first = refresh(settings, postgres_engine, month="2026-11", raw_root=raw, offline=True)
    retry = refresh(settings, postgres_engine, month="2026-11", raw_root=raw, offline=True)
    assert retry["release_id"] == first["release_id"] and retry["reused"]
    manifest = json.loads(
        (settings.release_root / first["release_id"] / "release.json").read_text()
    )
    assert {s["month"] for s in manifest["sources"] if s["dataset"] == "pricecatcher"} == {
        "2026-10",
        "2026-11",
    }
    assert manifest["rules_version"] == "pilot-prices-v2-half-sen"


def test_default_month_rolls_over_without_selecting_future_bundles(
    postgres_engine, release_fixture, tmp_path, monkeypatch
):
    from importlib import import_module

    module = import_module("pipelines.refresh")
    settings, _ = release_fixture
    for month in ["2026-11", "2026-12", "2027-01"]:
        (tmp_path / month).mkdir()
        (tmp_path / month / "manifest.json").write_text("{}")
    selected, downloaded = [], []
    candidate = tmp_path / "0e976735-8551-4c44-9009-a93a8be5b1e1"

    def build(manifests, _):
        selected.append([p.parent.name for p in manifests])
        return candidate

    monkeypatch.setattr(module, "build_release", build)
    monkeypatch.setattr(module, "publish_release", lambda *_: {"job_id": "test", "reused": False})
    for day in [date(2026, 11, 30), date(2026, 12, 1)]:
        monkeypatch.setattr(module, "malaysia_today", lambda day=day: day)
        refresh(
            settings,
            postgres_engine,
            raw_root=tmp_path,
            download=lambda month, _: downloaded.append(month),
        )
    assert downloaded == ["2026-11", "2026-12"]
    assert selected == [["2026-11"], ["2026-11", "2026-12"]]
