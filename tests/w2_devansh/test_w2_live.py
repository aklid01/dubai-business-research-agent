from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app import llm
from app.config import get_settings
from app.contracts import SourceRecord
from app.export.validator import validate_report
from app.retrieval.extract import extract_html
from app.stages import analyst, coverage, planner, researcher, writer

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    os.getenv("W2_LIVE") != "1",
    reason="set W2_LIVE=1 (and provide .env) to run real LLM calls",
)

TOPICS = [
    (
        "What licence do I need to sell handmade goods online as a freelancer in Dubai?",
        ["uae-business", "dmcc-home"],
    ),
    (
        "Does a new Dubai company need to register for UAE corporate tax and sponsor employee visas?",
        ["fta-corporate-tax", "uae-residence-visa"],
    ),
]


def _pages(slugs):
    cache = REPO_ROOT / "canned_cache"
    meta = {
        p["slug"]: p for p in json.loads((cache / "meta.json").read_text())["pages"]
    }
    out = []
    for n, slug in enumerate(slugs, start=1):
        entry = meta[slug]
        title, md = extract_html(
            (cache / entry["file"]).read_text(encoding="utf-8", errors="ignore")
        )
        out.append(
            (
                SourceRecord(
                    id=f"live-s{n}",
                    session_id="live",
                    url=entry["url"],
                    title=title or slug,
                    domain=entry.get("domain", ""),
                    provider="canned",
                    fetch_status="ok",
                ),
                md[:40000],
            )
        )
    return out


@pytest.mark.asyncio
@pytest.mark.parametrize("topic,slugs", TOPICS)
async def test_live_pipeline(monkeypatch, topic, slugs):
    monkeypatch.setenv("FAKE_MODE", "0")
    get_settings.cache_clear()
    if get_settings().fake_mode:
        pytest.skip("no Azure credentials in .env")
    llm.reset_usage()

    plan_out = await planner.plan(topic)
    assert 4 <= len(plan_out.questions) <= 6
    pages = _pages(slugs)
    tables = []
    for qn, question in enumerate(plan_out.questions[:2], start=1):
        qid = f"live-q{qn}"
        evidence = []
        for src, md in pages:
            evidence += await researcher.extract(qid, question, src.id, src.title, md)
        for ev in evidence:
            page = dict((s.id, m) for s, m in pages)[ev.source_id]
            assert researcher.quote_in_page(ev.quote, page)
        tables.append(await analyst.analyze(qid, question, evidence))
    decision = await coverage(tables, iteration=1)
    report = await writer.write(plan_out, tables, [s for s, _ in pages])
    _, stats = validate_report(report.markdown, [s for s, _ in pages])
    print(
        f"\n{topic}\n  tables={[t.coverage for t in tables]} coverage_done={decision.done} "
        f"citations={stats} usage={llm.LAST_USAGE}"
    )
    assert stats["orphaned_stripped"] == 0 and stats["orphaned_rewritten"] == 0
