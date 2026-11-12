import io
import json
import urllib.error
import urllib.request

import pytest

from pipelines import download


class Response(io.BytesIO):
    def __init__(self, content, url):
        super().__init__(content)
        self.url = url
        self.headers = {"Content-Length": str(len(content)), "ETag": "opaque-etag"}


def fake_transport(monkeypatch, *, content=b"PAR1snapshot-1PAR1", fail_at=None):
    attempts = []

    class Opener:
        def open(self, request, timeout):
            attempts.append(request.full_url)
            if fail_at and fail_at(request.full_url, len(attempts)):
                raise urllib.error.URLError("synthetic network failure")
            return Response(content, request.full_url)

    monkeypatch.setattr(download.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(download.time, "sleep", lambda _: None)
    return attempts


def test_identical_download_preserves_original_metadata_and_revision_preserves_both(
    monkeypatch, tmp_path
):
    fake_transport(monkeypatch)
    first = download.acquire("pricecatcher", "2026-11", tmp_path)
    again = download.acquire("pricecatcher", "2026-11", tmp_path)
    assert again == first
    fake_transport(monkeypatch, content=b"PAR1snapshot-2PAR1")
    revised = download.acquire("pricecatcher", "2026-11", tmp_path)
    assert revised["sha256"] != first["sha256"]
    assert len(list((tmp_path / "2026-11" / "pricecatcher").glob("*.parquet"))) == 2
    assert not list(tmp_path.rglob("*.part"))


def test_bounded_retry_and_failed_bundle_keeps_previous_manifest(monkeypatch, tmp_path):
    fake_transport(monkeypatch)
    manifest = download.download_bundle("2026-11", tmp_path)
    original = manifest.read_bytes()
    attempts = fake_transport(monkeypatch, fail_at=lambda url, n: "lookup_item" in url)
    with pytest.raises(urllib.error.URLError):
        download.download_bundle("2026-11", tmp_path)
    assert len([url for url in attempts if "lookup_item" in url]) == 3
    assert manifest.read_bytes() == original
    assert not list(tmp_path.rglob("*.part"))


def test_downloader_rejects_non_parquet_and_disallowed_paths(monkeypatch, tmp_path):
    fake_transport(monkeypatch, content=b"not-parquet")
    with pytest.raises(ValueError, match="Parquet"):
        download.acquire("pricecatcher", "2026-11", tmp_path)
    with pytest.raises(ValueError, match="allowlist"):
        download.acquire("../../private", "2026-11", tmp_path)
    with pytest.raises(ValueError, match="YYYY-MM"):
        download.acquire("pricecatcher", "2026-13", tmp_path)
    request = urllib.request.Request(download.BASE + "lookup_item.parquet")
    with pytest.raises(ValueError, match="allowlist"):
        download.OfficialRedirects().redirect_request(
            request, None, 302, "redirect", {}, "https://other.example/lookup_item.parquet"
        )


def test_bundle_history_remains_immutable_when_upstream_changes(monkeypatch, tmp_path):
    fake_transport(monkeypatch)
    manifest = download.download_bundle("2026-11", tmp_path)
    original = json.loads(manifest.read_text())
    fake_transport(monkeypatch, content=b"PAR1changedPAR1")
    download.download_bundle("2026-11", tmp_path)
    bundles = list((tmp_path / "2026-11").glob("bundle_*.json"))
    assert len(bundles) == 2
    assert original in [json.loads(path.read_text()) for path in bundles]
