from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.contracts import SearchHit

from . import domains as _domains

_TRACKING_PARAMS_PREFIX = ("utm_",)
_TRACKING_PARAMS_EXACT = {
    "gclid",
    "fbclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "_ga",
    "hsLang",
}

CROSS_QUERY_BONUS = 0.1


@dataclass
class RawHit:
    hit: SearchHit
    query_index: int
    position: int


@dataclass
class RankResult:
    hits: list[SearchHit]
    reserve: list[SearchHit]
    total_raw: int = 0
    rejected_not_official: int = 0
    rejected_blocked: int = 0
    duplicates_merged: int = 0
    blocked_by_domain: dict[str, int] = field(default_factory=dict)
    rejected_not_official_hosts: dict[str, int] = field(default_factory=dict)

    def counts(self) -> dict:
        return {
            "total_raw": self.total_raw,
            "kept": len(self.hits),
            "reserve": len(self.reserve),
            "rejected_not_official": self.rejected_not_official,
            "rejected_blocked": self.rejected_blocked,
            "duplicates_merged": self.duplicates_merged,
            "blocked_by_domain": dict(self.blocked_by_domain),
        }


def clean_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port
    netloc = host
    if port and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        netloc = f"{host}:{port}"
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(_TRACKING_PARAMS_PREFIX)
        and k not in _TRACKING_PARAMS_EXACT
    ]
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, urlencode(query), ""))


def dedupe_key(url: str) -> str:
    cleaned = clean_url(url)
    parts = urlsplit(cleaned)
    host = parts.netloc
    host = host.removeprefix("www.")
    path = parts.path.lower() if parts.path else "/"
    return f"{host}{path}?{parts.query}" if parts.query else f"{host}{path}"


def normalise_blocklist(blocked_domains: list[str] | None) -> list[str]:
    out: list[str] = []
    for item in blocked_domains or []:
        item = (item or "").strip().lower()
        if not item:
            continue
        if "://" in item:
            item = _domains.host_of(item)
        item = item.removeprefix("www.")
        out.append(item.rstrip("/"))
    return out


def rank_hits(
    raw: list[RawHit],
    blocked_domains: list[str] | None = None,
    max_results: int = 8,
    allowed_domains: list[str] | None = None,
) -> RankResult:
    allowed = (
        allowed_domains
        if allowed_domains is not None
        else (_domains.ALLOWED_DOMAINS + _domains.PRIVATE_REGISTRAR_DOMAINS)
    )
    blocked = normalise_blocklist(blocked_domains)
    result = RankResult(hits=[], reserve=[], total_raw=len(raw))

    best: dict[str, list] = {}
    order = 0
    for r in raw:
        url = r.hit.url
        if not _domains.matching_domain(url, allowed):
            result.rejected_not_official += 1
            host = _domains.host_of(url) or "(no host)"
            result.rejected_not_official_hosts[host] = (
                result.rejected_not_official_hosts.get(host, 0) + 1
            )
            continue
        bd = _domains.matching_domain(url, blocked) if blocked else None
        if bd:
            result.rejected_blocked += 1
            result.blocked_by_domain[bd] = result.blocked_by_domain.get(bd, 0) + 1
            continue

        score = 1.0 / (r.position + 1) + _domains.authority_bonus(url)
        key = dedupe_key(url)
        cleaned = r.hit.model_copy(update={"url": clean_url(url)})
        if key in best:
            result.duplicates_merged += 1
            entry = best[key]
            entry[3].add(r.query_index)
            entry[0] = max(entry[0], score)
            if len(cleaned.snippet) > len(entry[2].snippet):
                entry[2] = cleaned
        else:
            best[key] = [score, order, cleaned, {r.query_index}]
            order += 1

    def final_score(e: list) -> float:
        return e[0] + CROSS_QUERY_BONUS * (len(e[3]) - 1)

    ranked = sorted(best.values(), key=lambda e: (-final_score(e), e[1]))
    all_hits = [e[2] for e in ranked]
    cap = max(0, int(max_results))
    result.hits = all_hits[:cap]
    result.reserve = all_hits[cap:]
    return result
