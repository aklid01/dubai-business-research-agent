from __future__ import annotations

import os

import httpx

from app.contracts import SearchHit

from .domains import ALLOWED_DOMAINS, PRIVATE_REGISTRAR_DOMAINS
from .provider import ProviderError, ProviderUnavailable, SearchProvider

TAVILY_URL = "https://api.tavily.com/search"
TIMEOUT_S = 20.0


def build_payload(query: str, max_results: int) -> dict:
    return {
        "query": query,
        "search_depth": "basic",
        "max_results": max(1, min(20, int(max_results))),
        "include_domains": ALLOWED_DOMAINS + PRIVATE_REGISTRAR_DOMAINS,
    }


def parse_response(data: dict) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for item in data.get("results") or []:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        hits.append(
            SearchHit(
                url=url,
                title=(item.get("title") or "").strip(),
                snippet=(item.get("content") or "").strip(),
                provider="tavily",
            )
        )
    return hits


class TavilyProvider(SearchProvider):
    name = "tavily"

    def __init__(
        self, api_key: str | None = None, client: httpx.AsyncClient | None = None
    ) -> None:
        self._api_key = api_key
        self._client = client

    def _key(self) -> str:
        key = self._api_key
        if key is None:
            try:
                from app.config import get_settings

                key = get_settings().tavily_api_key
            except ImportError:
                key = ""
            key = key or os.getenv("TAVILY_API_KEY", "")
        if not key.strip():
            raise ProviderUnavailable("TAVILY_API_KEY not set")
        return key.strip()

    async def fetch_raw(self, query: str, max_results: int) -> dict:
        headers = {
            "Authorization": f"Bearer {self._key()}",
            "Content-Type": "application/json",
        }
        payload = build_payload(query, max_results)
        try:
            if self._client is not None:
                resp = await self._client.post(
                    TAVILY_URL, json=payload, headers=headers, timeout=TIMEOUT_S
                )
            else:
                async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
                    resp = await client.post(TAVILY_URL, json=payload, headers=headers)
        except httpx.HTTPError as e:
            raise ProviderError(f"tavily network error: {type(e).__name__}") from e
        if resp.status_code in (401, 403):
            raise ProviderError(
                f"tavily auth rejected (HTTP {resp.status_code}) - check TAVILY_API_KEY"
            )
        if resp.status_code == 429 or resp.status_code == 432:
            raise ProviderError(f"tavily rate/plan limit (HTTP {resp.status_code})")
        if resp.status_code >= 400:
            raise ProviderError(f"tavily HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as e:
            raise ProviderError("tavily returned non-JSON") from e

    async def search(self, query: str, max_results: int) -> list[SearchHit]:
        return parse_response(await self.fetch_raw(query, max_results))
