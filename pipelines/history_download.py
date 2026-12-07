"""Collect pinned monthly history for an offline audit, without publishing a release."""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from bakul_bijak.config import malaysia_today
from pipelines.download import acquire, atomic_json, validate_month


def month_range(start: str, end: str) -> list[str]:
    validate_month(start)
    validate_month(end)
    first = int(start[:4]) * 12 + int(start[5:]) - 1
    last = int(end[:4]) * 12 + int(end[5:]) - 1
    if not 0 <= last - first < 24:
        raise ValueError("Choose an ordered history window of at most 24 months")
    return [f"{n // 12:04}-{n % 12 + 1:02}" for n in range(first, last + 1)]


def collect(start: str, end: str, root: Path, as_of: date) -> Path:
    months = month_range(start, end)
    if end > as_of.strftime("%Y-%m"):
        raise ValueError("Cannot download a future observation month")

    def observation(month):
        source = acquire("pricecatcher", month, root)
        print(f"Pinned {month}: {source['bytes']:,} bytes", flush=True)
        return source

    with ThreadPoolExecutor(max_workers=2) as pool:
        sources = list(pool.map(observation, months))
    # These are current lookup snapshots, not fabricated historical vintages.
    sources.extend(acquire(name, end, root) for name in ["lookup_item", "lookup_premise"])
    manifest = {
        "version": 1,
        "start_month": start,
        "end_month": end,
        "as_of": as_of.isoformat(),
        "sources": sources,
    }
    fingerprint = hashlib.sha256(
        json.dumps(
            [
                start,
                end,
                as_of.isoformat(),
                [(s["dataset"], s["month"], s["sha256"]) for s in sources],
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    directory = root.parent / "inputs"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{as_of}-{fingerprint[:16]}.json"
    atomic_json(path, manifest, immutable=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-month", required=True)
    parser.add_argument("--end-month", required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, default=malaysia_today())
    parser.add_argument("--root", type=Path, default=Path("data/forecasting/raw"))
    args = parser.parse_args()
    print(
        f"Audit input manifest: {collect(args.start_month, args.end_month, args.root, args.as_of)}"
    )


if __name__ == "__main__":
    main()
