import pytest

from scripts.fetch_store_brand_sources import ReviewedRedirect, extract_source, reviewed_url


def test_restoration_accepts_exact_retailer_assets_and_blocks_other_paths_and_redirects():
    reviewed_url("https://maslee.com/")
    reviewed_url(
        "https://www.tfvaluemart.com.my/wp-content/uploads/2020/11/cropped-favicon-192x192.png"
    )
    reviewed_url("https://upload.wikimedia.org/wikipedia/commons/a/ab/Logo.svg")
    for url in [
        "http://maslee.com/",
        "https://maslee.com/unreviewed.svg",
        "https://www.tfvaluemart.com.my/wp-content/uploads/other.svg",
        "https://upload.wikimedia.org.evil.example/wikipedia/commons/a.svg",
        "https://user:secret@maslee.com/",
    ]:
        with pytest.raises(ValueError, match="Unreviewed logo download"):
            reviewed_url(url)
        with pytest.raises(ValueError, match="Unreviewed logo download"):
            ReviewedRedirect().redirect_request(None, None, 302, "Redirect", {}, url)


def test_inline_source_restoration_preserves_exact_svg_and_rejects_ambiguous_pages():
    source = {"download_url": "https://maslee.com/", "extraction": "maslee-brand-logo-svg"}
    svg = b'<svg class="brand-logo" viewBox="0 0 2 1"><title>Maslee Express</title></svg>'
    assert extract_source(b"<html>" + svg + b"</html>", source) == svg
    assert extract_source(svg, {}) == svg
    for html in [b"<html>Changed website</html>", svg + svg]:
        with pytest.raises(ValueError, match="Expected one official"):
            extract_source(html, source)
    for changed in [
        {**source, "extraction": "arbitrary"},
        {**source, "download_url": "https://unreviewed.example/"},
    ]:
        with pytest.raises(ValueError, match="Unsupported logo source extraction"):
            extract_source(svg, changed)
