from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.contracts import FetchResult

from .extract import extract

TIMEOUT_S = 20.0
MAX_BYTES = 2 * 1024 * 1024
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
    "Accept-Language": "en-US,en;q=0.9",
}
HTML_TYPES = ("text/html", "application/xhtml+xml")

_STRONG_BLOCK_MARKERS = (
    "cf-chl",
    "challenge-platform",
    "_incapsula_resource",
    "checking your browser before accessing",
    "attention required! | cloudflare",
)
_WEAK_BLOCK_MARKERS = (
    "enable javascript",
    "please enable js",
    "captcha",
    "access denied",
    "just a moment",
    "are you a robot",
    "request unsuccessful",
)
_SMALL_PAGE_BYTES = 20_000
_CHARSET_META_RE = re.compile(
    rb"<meta[^>]+charset=[\"']?([a-zA-Z0-9_\-]+)", re.IGNORECASE
)


@dataclass
class RawFetch:
    url: str
    final_url: str
    status: str
    http_status: int | None
    content_type: str
    html: str
    error: str | None
    truncated: bool = False


def classify_response(
    http_status: int, content_type: str, body: str
) -> tuple[str, str | None]:
    if http_status in (403, 429, 451):
        return "blocked", f"HTTP {http_status}"
    if http_status >= 400:
        return "failed", f"HTTP {http_status}"
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype and ctype not in HTML_TYPES:
        return "blocked", "non-html resource"
    low = (body or "").lower()
    if any(m in low for m in _STRONG_BLOCK_MARKERS):
        return "blocked", "anti-bot challenge page"
    if len(body or "") < _SMALL_PAGE_BYTES and any(
        m in low for m in _WEAK_BLOCK_MARKERS
    ):
        return "blocked", "suspected captcha / javascript-only page"
    return "ok", None


def _decode(raw: bytes, header_charset: str | None) -> str:
    enc = header_charset
    if not enc:
        m = _CHARSET_META_RE.search(raw[:4096])
        enc = m.group(1).decode("ascii", "ignore") if m else "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


async def fetch_raw(url: str, client: httpx.AsyncClient | None = None) -> RawFetch:
    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(
            timeout=TIMEOUT_S, follow_redirects=True, headers=DEFAULT_HEADERS
        )
    try:
        async with client.stream("GET", url) as resp:
            ctype = resp.headers.get("content-type", "")
            base_type = ctype.split(";")[0].strip().lower()
            if resp.status_code < 400 and base_type and base_type not in HTML_TYPES:
                return RawFetch(
                    url,
                    str(resp.url),
                    "blocked",
                    resp.status_code,
                    ctype,
                    "",
                    "non-html resource",
                )
            buf = bytearray()
            truncated = False
            async for chunk in resp.aiter_bytes():
                buf.extend(chunk)
                if len(buf) >= MAX_BYTES:
                    truncated = True
                    del buf[MAX_BYTES:]
                    break
            body = _decode(bytes(buf), resp.charset_encoding)
            status, error = classify_response(resp.status_code, ctype, body)
            return RawFetch(
                url,
                str(resp.url),
                status,
                resp.status_code,
                ctype,
                body,
                error,
                truncated,
            )
    except httpx.TimeoutException:
        return RawFetch(url, url, "failed", None, "", "", "timeout")
    except httpx.HTTPError as e:
        return RawFetch(
            url, url, "failed", None, "", "", f"network error: {type(e).__name__}"
        )
    finally:
        if own_client:
            await client.aclose()


async def fetch(url: str) -> FetchResult:
    from app.discovery.canned import discovery_mode

    if discovery_mode() == "canned":
        return await fetch_from_cache(url)
    live = await fetch_live(url)
    if live.status == "ok" or os.getenv("W3_CACHE_FALLBACK", "1").strip() == "0":
        return live
    cached = await fetch_from_cache(url)
    if cached.status == "ok":
        cached.error = f"served saved copy from canned_cache (live fetch {live.status}: {live.error})"
        return cached
    return live


_MIN_CONTENT_CHARS = 200


def _finish(url: str, html: str, base_url: str | None = None) -> FetchResult:
    title, markdown = extract(html, base_url or url)
    if not markdown or len(markdown.strip()) < _MIN_CONTENT_CHARS:
        return FetchResult(
            url=url, status="blocked", title=title, error="no extractable content"
        )
    return FetchResult(url=url, status="ok", title=title, markdown=markdown)


async def fetch_live(url: str) -> FetchResult:
    raw = await fetch_raw(url)
    if raw.status != "ok":
        return FetchResult(url=url, status=raw.status, error=raw.error)
    return await asyncio.to_thread(_finish, url, raw.html, raw.final_url)


def canned_cache_dir() -> Path:
    from app.discovery.canned import cache_dir

    return cache_dir()


def load_canned_pages() -> list[tuple[dict, str]]:
    from app.discovery.canned import load_manifest

    pages = []
    for entry in load_manifest():
        p = canned_cache_dir() / entry.get("file", "")
        if not p.is_file():
            continue
        _, text = extract(
            p.read_text(encoding="utf-8", errors="replace"), entry.get("url")
        )
        if text:
            pages.append((entry, text))
    return pages


async def fetch_from_cache(url: str) -> FetchResult:
    from app.discovery.canned import manifest_entry, resolve_cached_path

    path = resolve_cached_path(url)
    if path is None:
        return FetchResult(url=url, status="failed", error="page not in canned_cache")
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    entry = manifest_entry(url) or {}
    res = await asyncio.to_thread(_finish, url, html, entry.get("url", url))
    if res.status == "ok":
        res.title = entry.get("title") or res.title
    return res
