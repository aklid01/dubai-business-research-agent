from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import get_settings
from app.contracts import SourceRecord
from app.export.validator import validate_report
from app.retrieval.extract import extract_html
from app.stages import analyst, coverage, planner, researcher, writer

DEMO_TOPIC = (
    "What licence do I need to sell handmade products online as a freelancer in Dubai?"
)
DEMO_CONSTRAINTS = ["budget under AED 20,000", "no physical retail shop"]


def load_canned_pages(limit: int = 2) -> list[tuple[SourceRecord, str]]:
    cache_dir = REPO_ROOT / "canned_cache"
    manifest = json.loads((cache_dir / "meta.json").read_text(encoding="utf-8"))
    results: list[tuple[SourceRecord, str]] = []
    for idx, entry in enumerate(manifest.get("pages", []), start=1):
        if len(results) >= limit:
            break
        html_path = cache_dir / entry["file"]
        raw_html = html_path.read_text(encoding="utf-8", errors="ignore")
        title, markdown = extract_html(raw_html)
        if not markdown:
            continue
        source = SourceRecord(
            id=f"demo-s{idx}",
            session_id="w2-demo",
            url=entry["url"],
            title=title or entry.get("title", entry["url"]),
            domain=entry.get("domain", ""),
            provider="canned",
            fetch_status="ok",
        )
        results.append((source, markdown))
    return results


async def run_demo() -> None:
    settings = get_settings()
    print("=" * 72)
    print(f"W2 STAGES DEMO | fake_mode={settings.fake_mode}")
    print(f"Topic: {DEMO_TOPIC}")
    print(f"Constraints: {DEMO_CONSTRAINTS}")
    print("=" * 72)

    print("\n[1/6] PLAN")
    plan_out = await planner.plan(DEMO_TOPIC, constraints=DEMO_CONSTRAINTS)
    print(f"  Objective  : {plan_out.objective}")
    print(f"  Constraints: {plan_out.constraints}")
    print(f"  Questions ({len(plan_out.questions)}):")
    for i, q in enumerate(plan_out.questions, start=1):
        print(f"    Q{i}: {q}")

    print("\n[2/6] EXTRACT")
    pages = load_canned_pages(limit=2)
    assert len(pages) == 2, f"Expected 2 cached pages, got {len(pages)}"
    sources = [src for src, _ in pages]
    qid = "demo-q1"
    question_text = plan_out.questions[0]
    all_evidence = []
    for source, markdown in pages:
        items = await researcher.extract(
            question_id=qid,
            question_text=question_text,
            source_id=source.id,
            page_title=source.title,
            page_markdown=markdown,
        )
        print(
            f"  Source {source.id} ({source.domain}): extracted {len(items)} evidence items"
        )
        for ev in items:
            print(f"    - [{ev.id}] (rel={ev.relevance:.2f}) {ev.finding[:90]}")
        all_evidence.extend(items)

    print("\n[3/6] ANALYZE")
    table = await analyst.analyze(qid, question_text, all_evidence)
    print(f"  Question: {table.question_text}")
    print(f"  Coverage: {table.coverage} | Claims: {len(table.claims)}")
    for idx, claim in enumerate(table.claims, start=1):
        conflict_tag = f" [CONFLICT: {claim.conflict_note}]" if claim.conflict else ""
        print(
            f"    {idx}. {claim.text[:100]} (sources={claim.source_ids}){conflict_tag}"
        )

    print("\n[4/6] COVERAGE")
    decision = await coverage([table], iteration=1, max_iterations=2)
    print(f"  Done       : {decision.done}")
    print(f"  Reason     : {decision.reason}")
    print(f"  Gap queries: {json.dumps(decision.gap_queries)}")

    print("\n[5/6] WRITE")
    report = await writer.write(plan_out, [table], sources)
    print(f"  Report length: {len(report.markdown)} chars")
    print("  Preview:")
    for line in report.markdown.splitlines()[:20]:
        print(f"    {line}")

    print("\n[6/6] VALIDATE CITATIONS")
    cleaned, stats = validate_report(report.markdown, sources)
    print(f"  Stats: {json.dumps(stats)}")
    assert stats["orphaned_stripped"] == 0 and stats["orphaned_rewritten"] == 0, (
        f"Orphaned citations detected: {stats}"
    )
    print(
        f"  Cleaned length: {len(cleaned)} chars | Status: PASS (0 orphaned citations)"
    )


if __name__ == "__main__":
    asyncio.run(run_demo())
