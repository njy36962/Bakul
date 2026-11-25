import json
from uuid import uuid4

from pipelines.google_store_geocoding import IDENTITY, prepare_estimates


def test_prepare_estimates_preserves_identity_and_ignores_country_pins(tmp_path):
    saved_root = tmp_path / "saved"
    saved_root.mkdir()
    release = str(uuid4())
    point = {
        "postalAddress": {"regionCode": "MY"},
        "location": {"latitude": 3.12, "longitude": 101.7},
        "granularity": "GEOMETRIC_CENTER",
        "types": ["route"],
    }
    country = dict(point, types=["country"], granularity="APPROXIMATE")
    foreign = dict(point, postalAddress={"regionCode": "PH"})
    rows = []
    for code, results in enumerate(([country, foreign, point], [country], []), 1):
        branch = dict(
            premise_code=code,
            expected_premise=f"Store {code}",
            expected_address="Street address",
            expected_district_id="district-1",
            review_id=None,
        )
        rows.append(branch)
        (saved_root / f"{code}.json").write_text(
            json.dumps(
                {
                    "release_id": release,
                    "branch": {key: branch[key] for key in IDENTITY},
                    "response": {"results": results},
                }
            )
        )

    output = tmp_path / "manifest.json"
    evidence = tmp_path / "evidence"
    summary = prepare_estimates(rows, saved_root, release, output, evidence)
    assert summary["counts"] == {"GEOMETRIC_CENTER": 1, "no_local_point": 1, "no_result": 1}
    [review] = json.loads(output.read_bytes())["reviews"]
    assert (review["premise_code"], review["status"], review["precision"]) == (
        1,
        "estimated",
        "approximate",
    )
    assert (review["latitude"], review["longitude"]) == ("3.120000", "101.700000")
    assert (evidence / review["evidence_sha256"]).read_bytes() == (
        saved_root / "1.json"
    ).read_bytes()
