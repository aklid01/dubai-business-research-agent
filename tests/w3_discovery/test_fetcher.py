import pytest
from real_urls import OFFICIAL

from app.retrieval.extract import extract
from app.retrieval.fetcher import (
    MAX_BYTES,
    canned_cache_dir,
    classify_response,
    fetch,
)


def test_403_and_429_are_blocked():
    assert classify_response(403, "text/html", "")[0] == "blocked"
    assert classify_response(429, "text/html", "")[0] == "blocked"


def test_other_http_errors_are_failed():
    assert classify_response(404, "text/html", "") == ("failed", "HTTP 404")
    assert classify_response(503, "text/html", "")[0] == "failed"


def test_pdf_and_images_are_blocked_as_non_html():
    assert classify_response(200, "application/pdf", "") == (
        "blocked",
        "non-html resource",
    )
    assert classify_response(200, "image/png", "") == ("blocked", "non-html resource")


def test_cloudflare_interstitial_is_blocked():
    assert (
        classify_response(200, "text/html", "<title>Just a moment...</title>")[0]
        == "blocked"
    )


def test_html_200_is_ok_at_this_stage():
    assert classify_response(200, "text/html; charset=utf-8", "")[0] == "ok"


def test_size_cap_is_about_2mb():
    assert MAX_BYTES == 2 * 1024 * 1024


from app.discovery.canned import load_manifest

SAVED = load_manifest()


@pytest.mark.skipif(not SAVED, reason="canned_cache/meta.json is empty")
@pytest.mark.parametrize("entry", SAVED, ids=lambda e: e.get("slug", "?"))
def test_saved_page_has_manifest_fields_and_text(entry):
    for key in ("slug", "url", "title", "domain", "file"):
        assert key in entry, key
    html = (canned_cache_dir() / entry["file"]).read_text(
        encoding="utf-8", errors="replace"
    )
    title, text = extract(html, entry["url"])
    assert len(text) > 300


@pytest.mark.skipif(not SAVED, reason="canned_cache/meta.json is empty")
@pytest.mark.asyncio
async def test_canned_fetch_serves_saved_copy(monkeypatch):
    monkeypatch.setenv("W3_DISCOVERY", "canned")
    res = await fetch(SAVED[0]["url"])
    assert res.status == "ok" and res.markdown


@pytest.mark.asyncio
async def test_canned_fetch_of_unsaved_page_fails_honestly(monkeypatch):
    monkeypatch.setenv("W3_DISCOVERY", "canned")
    res = await fetch("https://u.ae/en/this-page-was-never-saved")
    assert res.status == "failed"


@pytest.mark.skipif(not SAVED, reason="canned_cache/meta.json is empty")
@pytest.mark.asyncio
async def test_live_mode_falls_back_to_saved_copy(monkeypatch):
    from app.contracts import FetchResult
    from app.retrieval import fetcher

    async def site_refuses(url):
        return FetchResult(url=url, status="blocked", error="HTTP 403")

    monkeypatch.setenv("W3_DISCOVERY", "live")
    monkeypatch.setattr(fetcher, "fetch_live", site_refuses)
    res = await fetcher.fetch(SAVED[0]["url"])
    assert res.status == "ok" and "served saved copy" in res.error
    monkeypatch.setenv("W3_CACHE_FALLBACK", "0")
    assert (await fetcher.fetch(SAVED[0]["url"])).status == "blocked"


def test_skeleton_name_extract_html_exists():
    from app.retrieval.extract import extract_html

    assert extract_html("") == ("", "")


def _skip_if_no_internet(res):
    if (
        res.status == "failed"
        and res.error
        and ("network" in res.error or res.error == "timeout")
    ):
        pytest.skip(f"no internet from this machine ({res.error})")


@pytest.mark.network
@pytest.mark.asyncio
async def test_real_official_page(monkeypatch):
    monkeypatch.setenv("W3_DISCOVERY", "live")
    res = await fetch(OFFICIAL["mohre-work-permit-overseas"])
    _skip_if_no_internet(res)
    assert res.status in ("ok", "blocked")
    if res.status == "ok":
        assert len(res.markdown) > 200
    else:
        assert res.error


@pytest.mark.network
@pytest.mark.asyncio
async def test_real_pdf_is_refused(monkeypatch):
    monkeypatch.setenv("W3_DISCOVERY", "live")
    monkeypatch.setenv("W3_CACHE_FALLBACK", "0")
    res = await fetch("https://uaelegislation.gov.ae/en/legislations/1972/download")
    _skip_if_no_internet(res)
    if res.status == "ok":
        pytest.skip("server returned HTML for this link today")
    assert res.status == "blocked"
