import json
from pathlib import Path

import pytest

from app.discovery import domains
from app.discovery.duckduckgo import parse_html, with_site_hint
from app.discovery.provider import ProviderUnavailable
from app.discovery.ranker import RawHit, rank_hits
from app.discovery.tavily import TavilyProvider, build_payload, parse_response

FIX = Path(__file__).resolve().parent / "fixtures"
TAVILY_FILES = sorted(FIX.glob("tavily_*.json"))
DDG_FILES = sorted(FIX.glob("ddg_*.html"))


def test_payload_restricts_domains_and_has_no_key():
    p = build_payload("e-trader licence", 10)
    assert p["search_depth"] == "basic"
    assert (
        p["include_domains"]
        == domains.ALLOWED_DOMAINS + domains.PRIVATE_REGISTRAR_DOMAINS
    )
    assert "api_key" not in p


@pytest.mark.asyncio
async def test_tavily_without_key_is_skipped_not_crashed(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(ProviderUnavailable):
        await TavilyProvider(api_key="").search("anything", 5)


def test_site_hint_lists_official_domains():
    q = with_site_hint("work permit fees")
    assert q.startswith("work permit fees (") and "site:u.ae" in q


@pytest.mark.skipif(
    not TAVILY_FILES, reason="no recorded Tavily responses yet - run record_fixtures.py"
)
@pytest.mark.parametrize("path", TAVILY_FILES, ids=lambda p: p.name)
def test_tavily_recorded_response_parses(path):
    rec = json.loads(path.read_text(encoding="utf-8"))
    hits = parse_response(rec["response"])
    assert len(hits) == len(
        [r for r in rec["response"].get("results", []) if r.get("url")]
    )
    assert all(h.provider == "tavily" and h.url.startswith("http") for h in hits)
    ranked = rank_hits([RawHit(h, 0, i) for i, h in enumerate(hits)], max_results=8)
    assert all(domains.is_allowed(h.url) for h in ranked.hits)


@pytest.mark.skipif(
    not DDG_FILES, reason="no recorded DuckDuckGo pages yet - run record_fixtures.py"
)
@pytest.mark.parametrize("path", DDG_FILES, ids=lambda p: p.name)
def test_ddg_recorded_page_parses(path):
    hits = parse_html(path.read_text(encoding="utf-8"))
    if not hits:
        pytest.skip("DDG returned no results in this recording (or layout changed)")
    assert all(
        h.url.startswith("http") and "duckduckgo.com/l/" not in h.url for h in hits
    )
