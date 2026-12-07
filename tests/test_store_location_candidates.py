import hashlib
import json
from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import update

from bakul_bijak.database import premises
from bakul_bijak.publication import publish_release
from bakul_bijak.store_locations import LocationManifest
from pipelines.ingest import build_release
from pipelines.store_location_candidates import (
    Point,
    build_queue,
    directory_points,
    matches,
    osm_points,
    ring_point,
)


def point(*, address="No. 3, Jln Example, 81000 Kulai", latitude=1.6, name="Lotus's Kulai"):
    return Point((name,), address, latitude, 103.6, "Retailer", "https://example.test/store", ())


def test_matches_report_agreement_conflict_and_ambiguity():
    name = "LOTUS\N{RIGHT SINGLE QUOTATION MARK}S HYPERMARKET KULAI"
    address = "NO.3 JALAN EXAMPLE,TAMAN EXAMPLE,81000 KULAI"
    triage, candidates = matches(name, address, [point()])
    assert triage == "name_and_address"
    assert candidates[0]["address_agreements"] == {
        "street": ["jalan example"],
        "lot": ["3"],
        "postcode": ["81000"],
    }
    assert matches(name, address, [point(address="81000 Kulai")])[0] == "name_only"
    assert matches(name, address, [point(name="Lotus's Senai")]) == ("no_match", [])
    assert matches("AEON MALL KOTA BHARU", address, [point(name="Tesco Kota Bharu")]) == (
        "no_match",
        [],
    )
    assert matches(name, address, [point(latitude=1.62), point()])[0] == "ambiguous"
    assert matches(name, address, [point(latitude=1.62, address=""), point()])[0] == "ambiguous"
    assert matches(name, address, [point(latitude=1.60002), point()])[0] == "name_and_address"

    triage, candidates = matches(name, address, [point(address="PTD 7 Jalan Elsewhere, 81800")])
    assert triage == "address_conflict"
    assert set(candidates[0]["address_conflicts"]) == {"lot", "postcode", "street"}


def test_candidate_archives_keep_source_bytes(tmp_path):
    osm = tmp_path / "map.source"
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    osm.write_text(
        json.dumps(
            {
                "elements": [
                    {
                        "type": "node",
                        "id": 1,
                        "lat": 1.5,
                        "lon": 103.5,
                        "tags": {
                            "name": "Example Market",
                            "amenity": "marketplace",
                        },
                    },
                    {
                        "type": "node",
                        "id": 2,
                        "lat": 1.5,
                        "lon": 103.5,
                        "tags": {
                            "name": "Market Bus Stop",
                            "highway": "bus_stop",
                        },
                    },
                    {
                        "type": "way",
                        "id": 3,
                        "nodes": [1, 4, 5, 1],
                        "tags": {"name": "Market", "shop": "mall"},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (result,) = osm_points(osm, evidence)
    digest = hashlib.sha256(osm.read_bytes()).hexdigest()
    assert result.evidence_sha256 == (digest,)
    assert result.source_url == "https://www.openstreetmap.org/node/1"
    assert (evidence / digest).read_bytes() == osm.read_bytes()
    assert ring_point([(1, 103), (1, 104), (2, 104), (2, 103), (1, 103)]) == (1.5, 103.5)

    directory = tmp_path / "directory.json"
    record = {
        "name": "Example Market",
        "address": "Jalan Example",
        "latitude": 1.5,
        "longitude": 103.5,
        "source_name": "Example directory",
        "source_url": "https://example.test",
        "evidence_files": ["map.source"],
    }
    directory.write_text(json.dumps([record]), encoding="utf-8")
    (result,) = directory_points(directory, evidence)
    assert result.evidence_sha256 == (digest,)
    record["evidence_files"] = ["../outside.source"]
    directory.write_text(json.dumps([record]), encoding="utf-8")
    with pytest.raises(ValueError, match="beside or below"):
        list(directory_points(directory, evidence))


def test_queue_scopes_dates_and_quarantines_shared_candidate(postgres_engine, release_fixture):
    settings, bundle = release_fixture
    release = build_release([bundle()], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, release, settings)
    district = "pilot-district-1"
    with postgres_engine.begin() as c:
        c.execute(
            update(premises)
            .where(premises.c.release_id == release.name)
            .values(
                premise="Lotus's Kulai",
                address="Jalan Example",
                district_id=district,
            )
        )
        points = {district: [point()]}
        end_of_source = date(2026, 10, 8)
        queue = build_queue(c, release.name, points, end_of_source, 3, [1])
        assert queue["counts"] == {"ambiguous": 2}
        assert queue["release_id"] == release.name
        assert [
            (row["premise_code"], row["fresh_items"], row["fresh_staples"])
            for row in queue["branches"]
        ] == [(1, 1, 1), (2, 1, 1)]
        assert build_queue(c, release.name, points, date(2026, 10, 12), 3, [1])["counts"] == {}
        assert build_queue(c, release.name, points, date(2026, 9, 30), 3, [1])["counts"] == {}
        with pytest.raises(ValueError, match="Unknown districts"):
            build_queue(c, str(uuid4()), points, end_of_source, 3, [1])
    with pytest.raises(ValidationError):
        LocationManifest.model_validate(queue)
