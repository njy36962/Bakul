"""Restore reviewed source renditions by URL and hash; no new image selection."""

import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

WIKIMEDIA_HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org"}
REVIEWED_PHOTO_URLS = {
    "https://live.staticflickr.com/39/102891058_48bd326635_b.jpg",
    "https://media.springernature.com/full/springer-static/image/art%3A10.1186%2F"
    "s12917-021-03006-5/MediaObjects/12917_2021_3006_Fig1_HTML.png",
}
FRUITS_360_TRAINING = (
    "/fruits-360/fruits-360-original-size/d08d3d5b1abfdace697870b0f6aeee0a4edb74b4/Training/"
)


def reviewed_url(value):
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return False
    return (
        value in REVIEWED_PHOTO_URLS
        or parsed.hostname in WIKIMEDIA_HOSTS
        or (parsed.hostname == "images.unsplash.com" and parsed.path.startswith("/photo-"))
        or (
            parsed.hostname == "images.openfoodfacts.org"
            and parsed.path.startswith("/images/products/")
        )
        or (
            parsed.hostname == "raw.githubusercontent.com"
            and parsed.path.startswith(FRUITS_360_TRAINING)
        )
        or re.fullmatch(r"https://myharga\.kpdn\.gov\.my/myharga/mobile/apps/[1-9]\d*\.png", value)
        is not None
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nationwide", action="store_true")
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parent.parent
    root = (workspace / "data/media/sources").resolve()
    root.mkdir(parents=True, exist_ok=True)
    name = "nationwide_media_sources.json" if args.nationwide else "media_sources.json"
    sources = json.loads((workspace / "configs" / name).read_text(encoding="utf-8"))
    for item in sources["items"]:
        path = (workspace / item["source_file"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Source path escapes ignored source storage")
        expected = item["source_sha256"]
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Existing source differs for item {item['item_code']}")
            continue
        if not reviewed_url(item["source_download_url"]):
            raise ValueError("Unreviewed source download host")
        request = Request(
            item["source_download_url"],
            headers={
                "User-Agent": "BakulPilotMedia/0.1 (reviewed local photo restoration)",
            },
        )
        with urlopen(request, timeout=40) as response:
            if not reviewed_url(response.url):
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
