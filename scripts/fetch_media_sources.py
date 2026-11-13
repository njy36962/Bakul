"""Restore reviewed source renditions by URL and hash; no new image selection."""

import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main():
    workspace = Path(__file__).resolve().parent.parent
    root = (workspace / "data/media/sources").resolve()
    root.mkdir(parents=True, exist_ok=True)
    sources = json.loads((workspace / "configs/media_sources.json").read_text(encoding="utf-8"))
    for item in sources["items"]:
        path = (workspace / item["source_file"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Source path escapes ignored source storage")
        expected = item["source_sha256"]
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Existing source differs for item {item['item_code']}")
            continue
        parsed = urlsplit(item["source_download_url"])
        if (
            parsed.scheme != "https"
            or parsed.hostname
            not in {
                "upload.wikimedia.org",
                "thumb.wikimedia.org",
            }
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Unreviewed source download host")
        request = Request(
            item["source_download_url"],
            headers={
                "User-Agent": "BakulPilotMedia/0.1 (reviewed local photo restoration)",
            },
        )
        with urlopen(request, timeout=40) as response:
            if urlsplit(response.url).hostname not in {
                "upload.wikimedia.org",
                "thumb.wikimedia.org",
            }:
                raise ValueError("Unexpected source redirect")
            data = response.read(12_000_001)
        if len(data) > 12_000_000 or hashlib.sha256(data).hexdigest() != expected:
            message = f"Source changed for item {item['item_code']}; new review required"
            raise ValueError(message)
        path.write_bytes(data)
        print(f"Restored reviewed source for item {item['item_code']}", flush=True)
        time.sleep(2)


if __name__ == "__main__":
    main()
