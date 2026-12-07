"""Acquire official Parquet snapshots without overwriting historical content."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo

BASE = "https://storage.data.gov.my/pricecatcher/"
DATASETS = {"pricecatcher", "lookup_item", "lookup_premise"}
MAX_BYTES = 256 * 1024 * 1024


def validate_month(month: str) -> None:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("month must be YYYY-MM")


class OfficialRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        target = urlparse(new_url)
        if (
            target.scheme != "https"
            or target.netloc != "storage.data.gov.my"
            or target.path != urlparse(request.full_url).path
            or target.query
        ):
            raise ValueError("Redirect outside the official source allowlist")
        return super().redirect_request(request, fp, code, message, headers, new_url)


def atomic_json(path: Path, value: dict, *, immutable=False) -> None:
    temporary = path.with_name(path.name + f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        if immutable:
            try:
                temporary.rename(path)
            except FileExistsError:
                pass
        else:
            temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def acquire(dataset: str, month: str, root: Path) -> dict:
    validate_month(month)
    if dataset not in DATASETS:
        raise ValueError("Dataset is outside the official source allowlist")
    filename = (
        f"pricecatcher_{month}.parquet" if dataset == "pricecatcher" else f"{dataset}.parquet"
    )
    url = BASE + filename
    destination = root / month / dataset
    destination.mkdir(parents=True, exist_ok=True)
    partial = destination / f"download-{uuid4().hex}.part"
    for attempt in range(3):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "Bakul-Bijak/0.1 (feasibility)"}
            )
            opener = urllib.request.build_opener(OfficialRedirects())
            with opener.open(request, timeout=90) as response:
                target = urlparse(response.url)
                if target.scheme != "https" or target.netloc != "storage.data.gov.my":
                    raise ValueError("Source redirected outside the official storage host")
                received = 0
                with partial.open("wb") as output:
                    while block := response.read(1024 * 1024):
                        received += len(block)
                        if received > MAX_BYTES:
                            raise ValueError("Source exceeds the bounded download size")
                        output.write(block)
                headers = dict(response.headers)
                expected = response.headers.get("Content-Length")
                if expected is not None and received != int(expected):
                    raise OSError("Source download was truncated")
            with partial.open("rb") as stream:
                if stream.read(4) != b"PAR1":
                    raise ValueError(f"Not a Parquet source: {url}")
                stream.seek(-4, 2)
                if stream.read(4) != b"PAR1":
                    raise ValueError(f"Missing Parquet footer: {url}")
            sha = digest(partial)
            snapshot = destination / f"{sha}.parquet"
            if snapshot.exists():
                if digest(snapshot) != sha:
                    raise ValueError("Archived snapshot has been modified")
                partial.unlink()
            else:
                try:
                    partial.rename(snapshot)
                except FileExistsError:
                    if digest(snapshot) != sha:
                        raise ValueError("Concurrent archived snapshot differs") from None
                    partial.unlink()
            metadata = {
                "dataset": dataset,
                "month": month,
                "url": url,
                "sha256": sha,
                "bytes": snapshot.stat().st_size,
                "retrieved_at_utc": datetime.now(UTC).isoformat(),
                "etag": headers.get("ETag"),
                "last_modified": headers.get("Last-Modified"),
                "path": snapshot.as_posix(),
            }
            sidecar = snapshot.with_suffix(".json")
            if not sidecar.exists():
                atomic_json(sidecar, metadata, immutable=True)
            metadata = json.loads(sidecar.read_text(encoding="utf-8"))
            return metadata
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)
        finally:
            partial.unlink(missing_ok=True)
    raise AssertionError("Retry loop exhausted")


def download_bundle(month: str, root: Path = Path("data/raw")) -> Path:
    sources = [
        acquire(name, month, root) for name in ["pricecatcher", "lookup_item", "lookup_premise"]
    ]
    bundle = {"month": month, "sources": sources}
    fingerprint = hashlib.sha256(
        json.dumps([(s["dataset"], s["sha256"]) for s in sources], sort_keys=True).encode()
    ).hexdigest()
    # Keep every complete bundle when sources change; manifest.json is the latest pointer.
    atomic_json(root / month / f"bundle_{fingerprint}.json", bundle, immutable=True)
    manifest = root / month / "manifest.json"
    atomic_json(manifest, bundle)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--month", default=datetime.now(ZoneInfo("Asia/Kuala_Lumpur")).strftime("%Y-%m")
    )
    parser.add_argument("--root", type=Path, default=Path("data/raw"))
    args = parser.parse_args()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", args.month):
        parser.error("month must be YYYY-MM")
    manifest = download_bundle(args.month, args.root)
    print(f"Manifest: {manifest}")


if __name__ == "__main__":
    main()
