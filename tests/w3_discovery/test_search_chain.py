import json
from pathlib import Path

import pytest

from app.contracts import SearchHit
from app.discovery import domains
from app.discovery import provider as prov
from app.discovery.tavily import parse_response

FIX = Path(__file__).resolve().parent / "fixtures"
TAVILY_FILES = sorted(FIX.glob("tavily_*.json"))


class Broken(prov.SearchProvider):
    name = "broken"

    async def search(self, query, max_results):
        raise prov.ProviderError("simulated outage")


class NotConfigured(prov.SearchProvider):
    name = "not-configured"

    async def search(self, query, max_results):
        raise prov.ProviderUnavailable("no key")


class Replay(prov.SearchProvider):
    name = "replay"

    def __init__(self, hits: list[SearchHit]):
        self.hits = hits

    async def search(self, query, max_results):
        return self.hits[:max_results]


@pytest.mark.asyncio
async def test_all_providers_fail_raises_clear_error(monkeypatch):
    monkeypatch.setenv("W3_DISCOVERY", "live")
    monkeypatch.setattr(prov, "PROVIDER_CHAIN", [NotConfigured(), Broken()])
    with pytest.raises(prov.DiscoveryError) as e:
        await prov.search(["e-trader licence"], "sess-1")
    assert "All search providers failed" in str(e.value)


@pytest.mark.asyncio
async def test_no_queries_returns_empty(monkeypatch):
    monkeypatch.setenv("W3_DISCOVERY", "live")
    monkeypatch.setattr(prov, "PROVIDER_CHAIN", [Broken()])
    assert await prov.search([], "sess-1") == []


@pytest.mark.skipif(
    not TAVILY_FILES, reason="no recorded Tavily responses yet - run record_fixtures.py"
)
@pytest.mark.asyncio
async def test_falls_back_to_next_provider(monkeypatch):
    rec = json.loads(TAVILY_FILES[0].read_text(encoding="utf-8"))
    hits = parse_response(rec["response"])
    if not hits:
        pytest.skip("recorded response had no results")
    monkeypatch.setenv("W3_DISCOVERY", "live")
    monkeypatch.setattr(prov, "PROVIDER_CHAIN", [Broken(), Replay(hits)])
    report = await prov.search_detailed([rec["query"]], "sess-1", max_results=5)
    assert report.queries[0].provider_used == "replay"
    assert "broken" in report.queries[0].errors
    assert all(domains.is_allowed(h.url) for h in report.hits)
    assert len(report.hits) <= 5


@pytest.mark.asyncio
async def test_canned_mode_uses_only_saved_pages(monkeypatch):
    from app.discovery.canned import load_manifest
    from app.discovery.ranker import clean_url

    pages = load_manifest()
    if not pages:
        pytest.skip("canned_cache/meta.json is empty")
    monkeypatch.setenv("W3_DISCOVERY", "canned")
    report = await prov.search_detailed(
        ["work permit", "business licence"], "sess-1", max_results=5
    )
    assert report.hits, "saved pages should match these everyday queries"
    assert all(h.provider == "canned" for h in report.hits)
    assert {h.url for h in report.hits} <= {clean_url(p["url"]) for p in pages}


def test_fake_mode_selects_canned(monkeypatch):
    from app.discovery.canned import discovery_mode

    monkeypatch.delenv("W3_DISCOVERY", raising=False)
    monkeypatch.setenv("W3_OFFLINE", "1")
    assert discovery_mode() == "canned"
    assert [p.name for p in prov.build_chain()] == ["canned"]
    monkeypatch.setenv("W3_DISCOVERY", "live")
    assert [p.name for p in prov.build_chain()] == ["tavily", "duckduckgo"]
