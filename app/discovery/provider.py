from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.contracts import SearchHit

from .ranker import RankResult, RawHit, rank_hits

log = logging.getLogger("w3.discovery")


class ProviderError(Exception):
    pass


class ProviderUnavailable(ProviderError):
    pass


class DiscoveryError(Exception):
    pass


class SearchProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def search(self, query: str, max_results: int) -> list[SearchHit]: ...


@dataclass
class QueryLog:
    query: str
    provider_used: str | None
    raw_count: int
    errors: dict[str, str] = field(default_factory=dict)


@dataclass
class SearchReport:
    session_id: str
    hits: list[SearchHit]
    reserve: list[SearchHit]
    counts: dict
    queries: list[QueryLog]


def build_chain(fake: bool | None = None) -> list[SearchProvider]:
    from .canned import CannedProvider, discovery_mode

    canned = discovery_mode() == "canned" if fake is None else fake
    return [CannedProvider()] if canned else PROVIDER_CHAIN


def _provider_chain() -> list[SearchProvider]:
    return build_chain()


async def _search_one(
    query: str, per_query: int, chain: list[SearchProvider]
) -> tuple[list[SearchHit], QueryLog]:
    qlog = QueryLog(query=query, provider_used=None, raw_count=0)
    for provider in chain:
        try:
            hits = await provider.search(query, per_query)
        except ProviderUnavailable as e:
            qlog.errors[provider.name] = f"unavailable: {e}"
            continue
        except Exception as e:
            qlog.errors[provider.name] = f"{type(e).__name__}: {e}"
            log.warning("provider %s failed for %r: %s", provider.name, query, e)
            continue
        if hits:
            qlog.provider_used = provider.name
            qlog.raw_count = len(hits)
            return hits, qlog
        qlog.errors[provider.name] = "no results"
    return [], qlog


async def search_detailed(
    queries: list[str],
    session_id: str,
    max_results: int = 8,
    *,
    blocked_domains: list[str] | None = None,
) -> SearchReport:
    chain = _provider_chain()
    queries = [q.strip() for q in queries if q and q.strip()]
    if not queries:
        return SearchReport(
            session_id, [], [], rank_hits([], blocked_domains, max_results).counts(), []
        )

    per_query = min(20, max(max_results * 2, 10))
    raw: list[RawHit] = []
    logs: list[QueryLog] = []
    for qi, q in enumerate(queries):
        hits, qlog = await _search_one(q, per_query, chain)
        logs.append(qlog)
        raw.extend(
            RawHit(hit=h, query_index=qi, position=pos) for pos, h in enumerate(hits)
        )

    hard_failures = [
        ql
        for ql in logs
        if ql.provider_used is None
        and ql.errors
        and all(not msg.startswith("no results") for msg in ql.errors.values())
    ]
    if len(hard_failures) == len(queries):
        detail = "; ".join(f"{ql.query!r}: {ql.errors}" for ql in logs)
        raise DiscoveryError(f"All search providers failed for all queries. {detail}")

    ranked: RankResult = rank_hits(
        raw, blocked_domains=blocked_domains, max_results=max_results
    )
    counts = ranked.counts()
    counts["providers"] = {ql.query: ql.provider_used for ql in logs}
    return SearchReport(session_id, ranked.hits, ranked.reserve, counts, logs)


async def search(
    queries: list[str],
    session_id: str,
    max_results: int = 8,
    *,
    blocked_domains: list[str] | None = None,
) -> list[SearchHit]:
    report = await search_detailed(
        queries, session_id, max_results, blocked_domains=blocked_domains
    )
    return report.hits


from .duckduckgo import DuckDuckGoProvider
from .tavily import TavilyProvider

PROVIDER_CHAIN: list[SearchProvider] = [TavilyProvider(), DuckDuckGoProvider()]
