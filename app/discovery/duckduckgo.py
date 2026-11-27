from __future__ import annotations

import asyncio
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from app.contracts import SearchHit

from .domains import GOVERNMENT_DOMAINS
from .provider import ProviderError, SearchProvider

DDG_HTML_URL = "https://html.duckduckgo.com/html/"
TIMEOUT_S = 20.0
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
SITE_HINT_DOMAINS = GOVERNMENT_DOMAINS[:6]


def with_site_hint(query: str) -> str:
    sites = " OR ".join(f"site:{d}" for d in SITE_HINT_DOMAINS)
    return f"{query} ({sites})"


def _unwrap_ddg_link(href: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parts = urlsplit(href)
    if parts.netloc.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
        target = parse_qs(parts.query).get("uddg", [""])[0]
        return unquote(target)
    return href


class _DDGHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict] = []
        self._in_title = False
        self._in_snippet = False
        self._cur: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            self._cur = {
                "url": _unwrap_ddg_link(a.get("href", "")),
                "title": "",
                "snippet": "",
            }
            self.results.append(self._cur)
            self._in_title = True
        elif "result__snippet" in classes and self._cur is not None:
            self._in_snippet = True

    def handle_endtag(self, tag):
        if tag == "a" and self._in_title:
            self._in_title = False
        elif self._in_snippet and tag in ("a", "div", "td"):
            self._in_snippet = False

    def handle_data(self, data):
        if self._cur is None:
            return
        if self._in_title:
            self._cur["title"] += data
        elif self._in_snippet:
            self._cur["snippet"] += data


def parse_html(html: str) -> list[SearchHit]:
    p = _DDGHTMLParser()
    p.feed(html)
    hits = []
    for r in p.results:
        url = r["url"].strip()
        if not url.startswith("http"):
            continue
        if "duckduckgo.com/y.js" in url:
            continue
        hits.append(
            SearchHit(
                url=url,
                title=" ".join(r["title"].split()),
                snippet=" ".join(r["snippet"].split()),
                provider="duckduckgo",
            )
        )
    return hits


def parse_ddgs_rows(rows: list[dict]) -> list[SearchHit]:
    return [
        SearchHit(
            url=r.get("href", ""),
            title=r.get("title", ""),
            snippet=r.get("body", ""),
            provider="duckduckgo",
        )
        for r in rows or []
        if (r.get("href") or "").startswith("http")
    ]


class DuckDuckGoProvider(SearchProvider):
    name = "duckduckgo"

    def __init__(self, use_ddgs: bool | None = None) -> None:
        self._use_ddgs = use_ddgs

    def _ddgs_available(self) -> bool:
        if self._use_ddgs is False:
            return False
        try:
            import ddgs
        except ImportError:
            return False
        return True

    async def _via_ddgs(self, query: str, max_results: int) -> list[SearchHit]:
        from ddgs import DDGS

        def run() -> list[dict]:
            return list(DDGS().text(query, max_results=max_results) or [])

        rows = await asyncio.to_thread(run)
        return parse_ddgs_rows(rows)

    async def fetch_html(self, query: str) -> str:
        try:
            async with httpx.AsyncClient(
                timeout=TIMEOUT_S,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
            ) as c:
                resp = await c.post(DDG_HTML_URL, data={"q": query})
        except httpx.HTTPError as e:
            raise ProviderError(f"duckduckgo network error: {type(e).__name__}") from e
        if resp.status_code != 200:
            raise ProviderError(f"duckduckgo HTTP {resp.status_code}")
        return resp.text

    async def _via_html(self, query: str, max_results: int) -> list[SearchHit]:
        return parse_html(await self.fetch_html(query))[:max_results]

    async def _one(self, query: str, max_results: int) -> list[SearchHit]:
        if self._ddgs_available():
            try:
                return await self._via_ddgs(query, max_results)
            except Exception:
                pass
        return await self._via_html(query, max_results)

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        hits = await self._one(with_site_hint(query), max_results)
        if not hits:
            hits = await self._one(query, max_results)
        return hits
