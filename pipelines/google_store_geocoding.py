"""Collect Google Geocoding address candidates for offline branch review."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID

from bakul_bijak.config import malaysia_today
from bakul_bijak.store_locations import LocationManifest
from pipelines.store_location_candidates import retain

ENDPOINT = "https://geocode.googleapis.com/v4/geocode/address"
KEY_ENV = "GOOGLE_GEOCODING_API_KEY"
REVIEWABLE = {"unreviewed", "pending"}
IDENTITY = ("premise_code", "expected_premise", "expected_address", "expected_district_id")
DEFAULT_REQUESTS_PER_MINUTE = 40
RATE_LIMIT_DELAYS = (30, 60)


def geocode(address, key):
    query = urlencode({"address.addressLines": address, "address.regionCode": "MY"})
    request = Request(
        f"{ENDPOINT}?{query}",
        headers={
            "X-Goog-Api-Key": key,
            "X-Goog-FieldMask": (
                "results.placeId,results.location,results.granularity,results.formattedAddress,"
                "results.postalAddress,results.addressComponents,results.types"
            ),
        },
    )
    with urlopen(request, timeout=20) as response:
        result = json.load(response)
    if not isinstance(result, dict) or not isinstance(result.get("results", []), list):
        raise ValueError("Invalid Google Geocoding response")
    return result


def malaysian_coordinates(result):
    country = result.get("postalAddress", {}).get("regionCode")
    if not country:
        country = next(
            (
                component.get("shortText")
                for component in result.get("addressComponents", [])
                if "country" in component.get("types", [])
            ),
            None,
        )
    lat = result.get("location", {}).get("latitude")
    lon = result.get("location", {}).get("longitude")
    if (
        country == "MY"
        and type(lat) in (int, float)
        and type(lon) in (int, float)
        and 0 <= lat <= 8
        and 99 <= lon <= 120
    ):
        return lat, lon
    return None


def candidate_status(response):
    results = response.get("results", [])
    if not results:
        return "no_result"
    if len(results) > 1:
        return "ambiguous"
    result = results[0]
    if malaysian_coordinates(result) is None:
        return "location_unconfirmed"
    if result.get("granularity") != "ROOFTOP":
        return "approximate"
    return "needs_branch_review"


def prepare_estimates(branches, saved_root, release, output, evidence_root):
    counts, reviews = Counter(), []
    evidence_root.mkdir(parents=True, exist_ok=True)
    for branch in branches:
        code = branch["premise_code"]
        path = saved_root / f"{int(code)}.json"
        if not path.is_file():
            counts["not_fetched"] += 1
            continue
        identity = {field: branch[field] for field in IDENTITY}
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["branch"] != identity or saved["release_id"] != release:
            raise ValueError(f"Stored evidence identity differs for store {code}")
        results = saved["response"].get("results", [])
        selected = next(
            (
                (result, point)
                for result in results
                if "country" not in result.get("types", [])
                and (point := malaysian_coordinates(result)) is not None
            ),
            None,
        )
        if selected is None:
            counts["no_local_point" if results else "no_result"] += 1
            continue
        result, (lat, lon) = selected
        granularity = result.get("granularity", "unreported")
        counts[granularity] += 1
        reviews.append(
            {
                **identity,
                "reviewed_release_id": release,
                "supersedes_review_id": branch["review_id"],
                "status": "estimated",
                "latitude": f"{lat:.6f}",
                "longitude": f"{lon:.6f}",
                "precision": "approximate",
                "source_name": "Google Geocoding API",
                "source_url": ENDPOINT,
                "evidence_sha256": retain(path, evidence_root),
                "reviewed_by": "Bakul estimated location import",
                "reviewed_on": malaysia_today(),
                "review_note": f"First usable Malaysian point for this address ({granularity}).",
            }
        )
    if reviews:
        manifest = LocationManifest.model_validate(
            {
                "version": 1,
                "kind": "premise_location_reviews",
                "reviews": reviews,
            }
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return {
        "prepared": len(reviews),
        "counts": dict(counts),
        "manifest": str(output) if reviews else None,
    }


def google_error(exc):
    with exc:
        try:
            payload = json.loads(exc.read(32768))["error"]
        except (KeyError, TypeError, ValueError, OSError):
            return None, None
    if not isinstance(payload, dict):
        return None, None
    status = payload.get("status")
    reason = next(
        (
            detail.get("reason")
            for detail in payload.get("details") or ()
            if isinstance(detail, dict) and detail.get("reason")
        ),
        None,
    )
    return tuple(
        value if isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", value) else None
        for value in (status, reason)
    )


def retry_after(header):
    if not header:
        return 0
    if header.isascii() and header.isdecimal():
        return int(header)
    try:
        return max(0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


def collect_candidates(batch, key, release, output, *, max_requests, requests_per_minute):
    counts = Counter()
    error = None
    pending = iter((identity, path) for identity, path in batch if not path.exists())
    current = next(pending, None)
    next_start = 0.0
    retries = 0
    requests = 0
    for index in range(max_requests):
        if current is None:
            break
        identity, path = current
        pause = next_start - monotonic()
        if pause > 0:
            sleep(pause)
        next_start = monotonic() + 60 / requests_per_minute
        requests += 1
        try:
            result = geocode(identity["expected_address"], key)
        except HTTPError as exc:
            after = retry_after(exc.headers.get("Retry-After") if exc.headers else None)
            provider_status, reason = google_error(exc)
            if exc.code == 404 and provider_status in {"NOT_FOUND", "ZERO_RESULTS"}:
                result = {"results": [], "provider_status": provider_status}
            else:
                error = {
                    "http_status": exc.code,
                    "google_status": provider_status,
                    "reason": reason,
                }
                if after:
                    error["retry_after_seconds"] = round(after, 1)
                if (
                    exc.code == 429
                    and (reason == "RATE_LIMIT_EXCEEDED" or (reason is None and after))
                    and retries < len(RATE_LIMIT_DELAYS)
                    and after <= 180
                    and index + 1 < max_requests
                ):
                    delay = max(after, RATE_LIMIT_DELAYS[retries])
                    print(
                        f"Google rate limit. Retrying store {identity['premise_code']} "
                        f"in {delay:.0f} seconds.",
                        file=sys.stderr,
                        flush=True,
                    )
                    next_start = max(next_start, monotonic() + delay)
                    retries += 1
                    continue
                break
        except (URLError, TimeoutError) as exc:
            error = {"reason": type(getattr(exc, "reason", exc)).__name__}
            break
        except ValueError:
            error = {"reason": "INVALID_PROVIDER_RESPONSE"}
            break
        status = candidate_status(result)
        candidate = {
            "release_id": release,
            "branch": identity,
            "source_url": ENDPOINT,
            "fetched_at_utc": datetime.now(UTC).isoformat(),
            "status": status,
            "response": result,
        }
        with TemporaryDirectory(dir=output) as directory:
            temporary = Path(directory) / path.name
            temporary.write_text(
                json.dumps(candidate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            temporary.replace(path)
        counts[status] += 1
        error = None
        retries = 0
        current = next(pending, None)
        if sum(counts.values()) % 50 == 0:
            print(f"Saved {sum(counts.values())} new results.", file=sys.stderr, flush=True)
    summary = {"saved": dict(counts), "requests": requests, "output": str(output)}
    if error:
        summary["failed"] = {"premise_code": identity["premise_code"], **error}
    print(json.dumps(summary))
    return int(error is not None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--max-requests", type=int, default=0)
    parser.add_argument("--prepare-estimates", type=Path, metavar="MANIFEST")
    parser.add_argument("--evidence-root", type=Path, default=Path("data/locations/evidence"))
    parser.add_argument("--requests-per-minute", type=int, default=DEFAULT_REQUESTS_PER_MINUTE)
    args = parser.parse_args()
    if args.max_requests < 0:
        parser.error("--max-requests must be zero or positive")
    if args.prepare_estimates and args.max_requests:
        parser.error("Prepare estimates from saved results without making live requests")
    if args.requests_per_minute < 1:
        parser.error("--requests-per-minute must be positive")

    queue = json.loads(args.queue.read_text(encoding="utf-8-sig"))
    if queue.get("kind") != "premise_location_queue" or queue.get("version") != 1:
        parser.error("Use an export from bakul_bijak.store_locations")
    release = str(UUID(queue["release_id"]))
    branches = [
        row
        for row in queue["branches"]
        if row["status"] in REVIEWABLE and (row["expected_address"] or "").strip()
    ]
    if len({row["premise_code"] for row in branches}) != len(branches) or any(
        row["reviewed_release_id"] != release for row in branches
    ):
        parser.error("Export contains duplicate stores or mixed release identities")

    output = Path("data/locations/google") / release
    if args.prepare_estimates:
        print(
            json.dumps(
                prepare_estimates(
                    branches, output, release, args.prepare_estimates, args.evidence_root
                )
            )
        )
        return
    batch = []
    for row in branches:
        identity = {field: row[field] for field in IDENTITY}
        path = output / f"{int(row['premise_code'])}.json"
        if path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached["branch"] != identity or cached["release_id"] != release:
                parser.error(f"Stored evidence identity differs for store {row['premise_code']}")
        else:
            batch.append((identity, path))
    print(
        json.dumps({"release_id": release, "eligible": len(branches), "remaining": len(batch)}),
        flush=True,
    )

    if not args.max_requests or not batch:
        return
    key = os.environ.get(KEY_ENV, "").strip()
    if not key and sys.stdin.isatty():
        key = getpass("Google Geocoding API key: ").strip()
    if not key:
        parser.error(f"Set {KEY_ENV} locally or run in a terminal for a hidden prompt")

    output.mkdir(parents=True, exist_ok=True)
    lock = output / "batch.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        parser.error(f"A batch already holds {lock}")
    try:
        return collect_candidates(
            batch,
            key,
            release,
            output,
            max_requests=args.max_requests,
            requests_per_minute=args.requests_per_minute,
        )
    finally:
        lock.unlink()


if __name__ == "__main__":
    sys.exit(main())
