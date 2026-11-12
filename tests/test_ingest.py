import csv
import json
from datetime import date

import duckdb
import pytest

from pipelines.ingest import build_release, verify_release


def test_identical_ingestion_reuses_immutable_release_and_revisions_get_new_identity(
    release_fixture,
):
    settings, bundle = release_fixture
    manifest = bundle()
    first = build_release([manifest], settings, as_of=date(2026, 11, 12))
    before = (first / "release.json").read_bytes()
    assert build_release([manifest], settings, as_of=date(2026, 11, 13)) == first
    assert (first / "release.json").read_bytes() == before
    revised = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    assert revised != first
    assert verify_release(first)["release_id"] == first.name


def test_month_boundary_keeps_both_months_and_calendar_gaps(release_fixture):
    settings, bundle = release_fixture
    path = build_release([bundle("2026-11"), bundle("2026-10")], settings, as_of=date(2026, 11, 12))
    m = verify_release(path)
    assert m["counts"]["published_observations"] == 32
    assert m["counts"]["min_observed_on"] == "2026-10-01"
    assert m["counts"]["max_observed_on"] == "2026-11-08"
    assert "2026-10-09" in m["missing_observation_dates"]
    assert "2026-10-31" in m["missing_observation_dates"]


def test_conflicting_key_unknown_item_and_invalid_price_are_quarantined(release_fixture):
    settings, bundle = release_fixture
    manifest = bundle(
        special=[("2026-10-02", 1, 1, 12), ("2026-10-03", 1, 999, 1), ("2026-10-04", 1, 2, -1)]
    )
    path = build_release([manifest], settings, as_of=date(2026, 11, 12))
    m = verify_release(path)
    assert m["quality"]["conflicting_rows"] == 2
    assert m["quality"]["unresolved_item_rows"] == 2
    assert m["quality"]["invalid_price_rows"] == 1
    assert m["counts"]["published_observations"] == 15
    c = duckdb.connect()
    assert (
        c.execute(
            "SELECT count(*) FROM read_parquet(?) WHERE date=? AND premise_code=1",
            [str(path / "published_observations.parquet"), "2026-10-02"],
        ).fetchone()[0]
        == 0
    )


def test_positive_flags_withheld_and_accept_review_is_bound_to_snapshot_and_value(release_fixture):
    settings, bundle = release_fixture
    manifest = bundle(revised_price=100)
    path = build_release([manifest], settings, as_of=date(2026, 11, 12))
    assert verify_release(path)["counts"]["positive_price_flags"] == 4
    assert verify_release(path)["counts"]["pilot_quarantined"] == 4
    sha = json.loads(manifest.read_text())["sources"][0]["sha256"]
    fields = [
        "snapshot_sha256",
        "date",
        "premise_code",
        "item_code",
        "price",
        "decision",
        "reason",
        "reviewed_by",
        "reviewed_on",
    ]
    with settings.review_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow(
            dict(
                zip(
                    fields,
                    [
                        sha,
                        "2026-10-02",
                        1,
                        1,
                        "100",
                        "accept",
                        "Synthetic verified value",
                        "test",
                        "2026-11-12",
                    ],
                    strict=True,
                )
            )
        )
    accepted = build_release([manifest], settings, as_of=date(2026, 11, 12))
    assert accepted != path
    assert verify_release(accepted)["counts"]["pilot_quarantined"] == 3
    revised = bundle(revised_price=101)
    changed = build_release([revised], settings, as_of=date(2026, 11, 12))
    assert verify_release(changed)["counts"]["pilot_quarantined"] == 4


def test_tampering_fails_integrity_and_does_not_make_another_release(release_fixture):
    settings, bundle = release_fixture
    manifest = bundle()
    data = json.loads(manifest.read_text())
    data["sources"][0]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="integrity"):
        build_release([manifest], settings, as_of=date(2026, 11, 12))
    assert not [p for p in settings.release_root.iterdir() if not p.name.startswith(".")]


def test_quarantine_gate_blocks_candidate_instead_of_succeeding_empty(release_fixture):
    settings, bundle = release_fixture
    settings.max_quarantine_fraction = 0
    with pytest.raises(ValueError, match="quarantine fraction"):
        build_release(
            [bundle(special=[("2026-10-03", 1, 999, 1)])], settings, as_of=date(2026, 11, 12)
        )


def test_future_observation_stays_quarantined_until_its_calendar_day(release_fixture):
    settings, bundle = release_fixture
    manifest = bundle("2026-11", special=[("2026-11-10", 1, 1, 10)])
    earlier = build_release([manifest], settings, as_of=date(2026, 11, 9))
    later = build_release([manifest], settings, as_of=date(2026, 11, 10))
    assert earlier != later
    assert verify_release(earlier)["quality"]["invalid_date_rows"] == 1
    assert verify_release(earlier)["counts"]["published_observations"] == 16
    assert verify_release(later)["counts"]["published_observations"] == 17
