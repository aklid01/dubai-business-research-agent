from __future__ import annotations

import json
import os
import re
from pathlib import Path

from app.contracts import SearchHit

from .provider import ProviderUnavailable, SearchProvider

CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "canned_cache")


def cache_dir() -> Path:
    return Path(os.getenv("W3_CANNED_CACHE_DIR") or CACHE_DIR).resolve()


def discovery_mode() -> str:
    explicit = os.getenv("W3_DISCOVERY", "").strip().lower()
    if explicit in {"live", "canned"}:
        return explicit
    if os.getenv("W3_OFFLINE", "").strip().lower() in {"1", "true", "yes"}:
        return "canned"
    try:
        from app.config import get_settings

        return "canned" if get_settings().fake_mode else "live"
    except ImportError:
        return "live"


def load_manifest() -> list[dict]:
    path = cache_dir() / "meta.json"
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("pages", [])
    except (OSError, ValueError):
        return []


def save_manifest(pages: list[dict]) -> None:
    path = cache_dir() / "meta.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pages": pages}, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def resolve_cached_path(url: str) -> str | None:
    from .ranker import dedupe_key

    key = dedupe_key(url)
    for entry in load_manifest():
        if entry.get("url") and dedupe_key(entry["url"]) == key:
            p = cache_dir() / entry["file"]
            if p.is_file():
                return str(p)
    return None


def manifest_entry(url: str) -> dict | None:
    from .ranker import dedupe_key

    key = dedupe_key(url)
    return next(
        (e for e in load_manifest() if e.get("url") and dedupe_key(e["url"]) == key),
        None,
    )


_STOPWORDS = {
    "a",
    "an",
    "the",
    "of",
    "in",
    "on",
    "for",
    "to",
    "and",
    "or",
    "is",
    "are",
    "do",
    "does",
    "i",
    "my",
    "what",
    "how",
    "which",
    "can",
    "with",
    "vs",
    "versus",
    "uae",
    "dubai",
}

_TEXT_CACHE: dict[str, str] = {}


def _page_text(entry: dict) -> str:
    f = entry.get("file", "")
    if f not in _TEXT_CACHE:
        from app.retrieval.extract import extract

        p = cache_dir() / f
        html = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        _TEXT_CACHE[f] = extract(html, entry.get("url"))[1]
    return _TEXT_CACHE[f]


class CannedProvider(SearchProvider):
    name = "canned"

    async def search(self, query: str, max_results: int = 6) -> list[SearchHit]:
        pages = load_manifest()
        if not pages:
            raise ProviderUnavailable(
                "canned_cache/meta.json is empty - run build_canned_cache.py"
            )
        terms = [
            t
            for t in re.findall(r"[a-z0-9\-]+", query.lower())
            if t not in _STOPWORDS and len(t) > 2
        ]
        scored = []
        for entry in pages:
            tags = " ".join(entry.get("tags", [])).lower()
            title = (entry.get("title") or "").lower()
            body = _page_text(entry).lower()
            score = (
                sum(3 for t in terms if t in tags)
                + sum(3 for t in terms if t in title)
                + sum(1 for t in terms if t in body)
            )
            if score:
                snippet = " ".join(_page_text(entry)[:300].split())
                scored.append(
                    (
                        score,
                        SearchHit(
                            url=entry["url"],
                            title=entry.get("title", entry["url"]),
                            snippet=snippet,
                            provider=self.name,
                        ),
                    )
                )
        scored.sort(key=lambda s: -s[0])
        return [h for _, h in scored[:max_results]]
