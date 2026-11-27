from __future__ import annotations

import html as _html
import re

import trafilatura

MIN_GOOD_CHARS = 400
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _trafilatura_text(html: str, url: str | None) -> str:
    common = dict(
        include_links=False, include_tables=True, include_comments=False, url=url
    )
    try:
        out = trafilatura.extract(html, output_format="markdown", **common)
    except (TypeError, ValueError):
        out = trafilatura.extract(html, output_format="txt", **common)
    return _tidy(out or "")


def _tidy(text: str) -> str:
    lines = [
        " ".join(ln.split())
        if not ln.lstrip().startswith(("|", "```"))
        else ln.rstrip()
        for ln in text.splitlines()
    ]
    out, blank = [], False
    for ln in lines:
        if not ln.strip():
            if not blank and out:
                out.append("")
            blank = True
            continue
        out.append(ln)
        blank = False
    return "\n".join(out).strip()


def _plain_text(html: str) -> str:
    text = re.sub(
        r"<(script|style|noscript|svg|template)[^>]*>.*?</\1>",
        " ",
        html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(
        r"</(p|div|li|h[1-6]|tr|section|article)>", "\n", text, flags=re.IGNORECASE
    )
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if len(ln) > 2)


def extract_title(html: str) -> str:
    try:
        meta = trafilatura.extract_metadata(html)
        if meta is not None and getattr(meta, "title", None):
            return meta.title.strip()
    except Exception:
        pass
    m = _TITLE_RE.search(html or "")
    return " ".join(_html.unescape(m.group(1)).split()) if m else ""


def extract(html: str, url: str | None = None) -> tuple[str, str]:
    if not html or not html.strip():
        return "", ""
    text = _trafilatura_text(html, url)
    if len(text) < MIN_GOOD_CHARS:
        plain = _plain_text(html)
        if len(plain) > len(text):
            text = plain
    return extract_title(html), text


def extract_html(raw_html: str) -> tuple[str, str]:
    return extract(raw_html)
