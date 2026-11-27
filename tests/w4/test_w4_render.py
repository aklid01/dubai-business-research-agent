import os

import pytest

from app.contracts import SourceRecord
from app.export import render as render_mod
from app.export.render import render, render_html

SOURCES = [
    SourceRecord(
        id="s1",
        session_id="t",
        url="https://u.ae/en/business",
        title="UAE business portal",
        domain="u.ae",
        provider="t",
        fetch_status="ok",
    ),
    SourceRecord(
        id="s2",
        session_id="t",
        url="https://www.dmcc.ae/",
        title="DMCC",
        domain="dmcc.ae",
        provider="t",
        fetch_status="ok",
    ),
]
REPORT = """# Freelance licence options in Dubai

**Objective:** compare options.

## Executive Summary

The e-trader licence is issued by DET [1]. Free zones offer permits [2].

| Option | Authority |
|---|---|
| e-trader | DET [1] |
| freelance permit | DMCC [2] |

## Sources

1. old writer list - should be replaced
"""


def test_html_has_title_page_citation_links_and_rebuilt_appendix():
    html = render_html(REPORT, SOURCES)
    assert "Freelance licence options in Dubai" in html
    assert '<a href="#src-1">1</a>' in html and 'id="src-2"' in html
    assert "<table>" in html
    assert "old writer list" not in html
    assert "https://www.dmcc.ae/" in html


def test_raw_html_from_model_is_escaped():
    html = render_html("# T\n\nBad <script>alert(1)</script> [1]\n", SOURCES)
    assert "<script>alert" not in html and "&lt;script" in html


@pytest.mark.asyncio
async def test_render_produces_real_pdf_and_cleans_temp(tmp_path):
    out = tmp_path / "artifacts" / "s-test"
    path = await render(REPORT, SOURCES, str(out))
    assert path.endswith("report.pdf") and os.path.exists(path)
    with open(path, "rb") as fh:
        assert fh.read(5) == b"%PDF-"
    assert not [f for f in os.listdir(out) if f.endswith(".html")]


@pytest.mark.asyncio
async def test_falls_back_to_reportlab_when_chromium_fails(tmp_path, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("chromium not installed")

    monkeypatch.setattr(render_mod, "_chromium_pdf", boom)
    path = await render(REPORT, SOURCES, str(tmp_path))
    with open(path, "rb") as fh:
        assert fh.read(5) == b"%PDF-"
