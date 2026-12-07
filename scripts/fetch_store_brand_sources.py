"""Restore reviewed logo originals by exact host, path, byte count and SHA-256."""

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
REVIEWED_ASSET_URLS = {
    "https://servay.com.my/img/logo.png",
    "https://tunasmanja.com/wp-content/uploads/2024/11/cropped-tmg-group-favicon-192x192.png",
    "https://thestore.com.my/images/logo.png",
    "https://www.tstore.com.my/images/logo03.png",
    "https://pacificgrocer-dept.com.my/images/logo.png",
    "https://everrise.com.my/wp-content/uploads/2022/06/logo.png",
    "https://cksgroup.com.my/wp-content/uploads/2024/05/CKS-Logo-v2.png",
    "https://www.billiongroup.com.my/wp-content/uploads/2024/12/SEMENYIH-PANTAI-TIMOR-LOGO-300x112.png",
    "https://bataras.com/wp-content/uploads/2022/05/LOGO-BTR-SDN-BHD-300x274.png",
    "https://villagegrocer.com.my/wp-content/uploads/2020/07/Village-Grocer-Logo.jpg.webp",
    "https://www.jayagrocer.com/cdn/shop/files/Jaya_grocer_Logo.jpg?v=1630593841&width=600",
    "https://maslee.com/",
    "https://www.tfvaluemart.com.my/wp-content/uploads/2020/11/cropped-favicon-192x192.png",
    "https://heromarket.com.my/wp-content/uploads/2026/11/hm_site_icon_2026_512-300x300.png",
    "https://www.hwathai.my/wp-content/uploads/2026/07/Hwa-Thai-Logo-08-120x120.png",
    "https://aeonbig.com.my/assets/images/company_logo/ABG.png",
    "https://www.billiongroup.com.my/wp-content/uploads/2026/07/BILLION-LOGO-14.1.png",
    "https://segigroup.com/wp-content/uploads/2026/10/cropped-Website-Icon-521-x-521px-192x192.png",
    "https://images.squarespace-cdn.com/content/v1/5fc85d663dfa7454edc09e9b/cc39f8d6-57b7-4413-a8ca-84084e3da156/COLDSTORAGE.png",
    "https://images.squarespace-cdn.com/content/v1/5fc85d663dfa7454edc09e9b/9053f651-8455-47ff-a8bb-5318f2c93a27/maslee-logo-2.png",
    "https://goldenbullaward.com/2023/wp-content/uploads/2023/07/my-outstanding-segar-logo.png",
    "https://www.delfimarketing.com.my/wp-content/uploads/2026/05/Delfi-Retail-Partner-NSK.jpg",
    "https://map.abuzzsolutions.asia/api/medias/poi/mapLogo/EN/37cfb19f-4b69-45d0-8859-e4e5ed3e3aff.png",
}


def reviewed_url(value):
    if value in REVIEWED_ASSET_URLS:
        return
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or url.netloc != "upload.wikimedia.org"
        or not url.path.startswith("/wikipedia/commons/")
    ):
        raise ValueError("Unreviewed logo download host/path")


def extract_source(data, source):
    extraction = source.get("extraction")
    if extraction is None:
        return data
    if extraction != "maslee-brand-logo-svg" or source["download_url"] != "https://maslee.com/":
        raise ValueError("Unsupported logo source extraction")
    matches = re.findall(
        r'<svg\b[^>]*\bclass="brand-logo"[^>]*>.*?</svg>', data.decode("utf-8"), re.DOTALL
    )
    if len(matches) != 1:
        raise ValueError("Expected one official Maslee brand-logo SVG")
    return matches[0].encode("utf-8")


class ReviewedRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        reviewed_url(newurl)
        return super().redirect_request(request, fp, code, message, headers, newurl)


def main():
    sources = json.loads((ROOT / "configs/store_brand_sources.json").read_text(encoding="utf-8"))
    allowed = (ROOT / "data/media/brand-review").resolve()
    for source in sources["sources"]:
        reviewed_url(source["download_url"])
        target = (ROOT / source["source_path"]).resolve()
        if not target.is_relative_to(allowed):
            raise ValueError("Logo source path escapes ignored source directory")
        data = target.read_bytes() if target.exists() else None
        if data is None:
            request = Request(
                source["download_url"],
                headers={"User-Agent": "Bakul-Bijak/0.1 (reviewed logo restoration)"},
            )
            with build_opener(ReviewedRedirect()).open(request, timeout=40) as response:
                reviewed_url(response.url)
                data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError("Logo download exceeds size limit")
            data = extract_source(data, source)
        if (
            len(data) != source["source_bytes"]
            or hashlib.sha256(data).hexdigest() != source["source_sha256"]
        ):
            raise ValueError(f"Logo source changed: {source['chain_id']}")
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix("." + uuid4().hex + ".part")
            try:
                temporary.write_bytes(data)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        print(f"Verified source {source['chain_id']}")


if __name__ == "__main__":
    main()
