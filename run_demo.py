import argparse
import asyncio
import json
import os

from app.config import get_settings
from app.contracts import ControlCommand, ControlType
from app.db import init_db
from app.orchestrator.runner import runner
from app.orchestrator.store import Store

DEMO_TOPIC = "What licence do I need to sell products online as a freelancer in Dubai"


def show(events):
    for event in events:
        payload = event["payload"]
        detail = ""
        if event["type"] == "evidence_added":
            detail = str(payload.get("finding", ""))[:90]
        elif event["type"] == "plan_ready":
            detail = f"{len(payload.get('questions', []))} questions"
        elif event["type"] == "export_done":
            detail = str(payload.get("pdf", ""))
        elif payload:
            detail = json.dumps(payload)[:90]
        print(f"  [{event['seq']:>3}] {event['type']:<22} {detail}")


async def wait_until(store, session_id, predicate, timeout=15):
    waited = 0.0
    while waited < timeout:
        events = store.list_events(session_id)
        if predicate(events):
            return events
        await asyncio.sleep(0.02)
        waited += 0.02
    raise TimeoutError("condition not met in time")


async def run_default(fresh: bool, with_controls: bool):
    settings = get_settings()
    init_db()
    store = Store()
    session_id = store.create_session(
        DEMO_TOPIC, constraints=["budget under AED 30,000"]
    )
    print(f"session {session_id} | fake_mode={settings.fake_mode}")
    print(f"topic: {DEMO_TOPIC}\n")

    if not with_controls:
        await runner.run_session(session_id)
    else:
        print("PHASE 1: instruction injected before start, pause injected mid-run")
        store.push_control(
            session_id,
            ControlCommand(
                type=ControlType.instruction, payload="Focus on free-zone options"
            ),
        )
        task = asyncio.create_task(runner.run_session(session_id))
        await wait_until(
            store,
            session_id,
            lambda evs: sum(1 for e in evs if e["type"] == "evidence_added") >= 2,
        )
        store.push_control(
            session_id, ControlCommand(type=ControlType.pause, payload=None)
        )
        await task
        print(f"  status after pause: {store.get_session(session_id)['status']}\n")

        print("PHASE 2: resume, then block one fetched source mid-run")
        store.push_control(
            session_id, ControlCommand(type=ControlType.resume, payload=None)
        )
        ok_source = next(
            s for s in store.list_sources(session_id) if s.fetch_status == "ok"
        )
        block_task = asyncio.create_task(
            _block_after_next_analyze(store, session_id, ok_source.id)
        )
        await runner.run_session(session_id)
        await block_task

    print("\nevent log:")
    show(store.list_events(session_id))
    session = store.get_session(session_id)
    report = store.get_report(session_id)
    print(
        f"\nfinal status: {session['status']} | tokens: {session['tokens_used']} | searches: {session['search_calls']}"
    )
    if report:
        print(
            f"report: artifacts/{session_id}/report.pdf | chars: {len(report['markdown'])} | partial: {report['partial']}"
        )


async def _block_after_next_analyze(store, session_id, source_id):
    before = sum(
        1 for e in store.list_events(session_id) if e["type"] == "analyze_done"
    )
    await wait_until(
        store,
        session_id,
        lambda evs: sum(1 for e in evs if e["type"] == "analyze_done") > before,
        timeout=20,
    )
    store.push_control(
        session_id, ControlCommand(type=ControlType.block, payload=source_id)
    )
    print(f"  >> queued block for source {source_id} after next analyze checkpoint")


async def run_module(module: str):
    init_db()
    if module == "w2":
        from app.stages import analyst, coverage, planner, researcher, writer

        session_id = Store().create_session("demo")
        plan = await planner.plan(
            "sell handmade perfumes online from Dubai", ["budget under AED 20,000"]
        )
        print("plan output:")
        print(json.dumps(plan.model_dump(), indent=2)[:1200])
        pages = _canned_pages()[:2]
        qid = f"{session_id}-q1"
        evidence = []
        for n, (title, text) in enumerate(pages, start=1):
            evidence.extend(
                await researcher.extract(
                    qid, plan.questions[0], f"{session_id}-s{n}", title, text
                )
            )
        print(
            f"\nextracted {len(evidence)} evidence entries from {len(pages)} canned pages"
        )
        table = await analyst.analyze(
            qid, plan.questions[0], [e.model_dump() for e in evidence]
        )
        print(f"claims: {len(table.claims)} | coverage: {table.coverage}")
        decision = await coverage([table], iteration=1)
        print(f"coverage: done={decision.done} reason={decision.reason}")
        report = await writer.write(plan.objective, [table], _fake_sources(len(pages)))
        print(f"\nreport ({len(report.markdown)} chars):\n{report.markdown[:800]}")
    elif module == "w3":
        from app.discovery import provider as discovery
        from app.retrieval.fetcher import fetch

        hits = await discovery.search(
            [
                "e-trader licence Dubai online business",
                "freelance permit free zone cost",
            ],
            session_id="w3-demo",
            max_results=6,
        )
        print(f"{len(hits)} ranked hits:")
        for hit in hits:
            print(f"  - [{hit.provider}] {hit.title[:70]} | {hit.url}")
        if hits:
            result = await fetch(hits[0].url)
            print(
                f"\nfetch {result.status}: {result.title[:70]} | {len(result.markdown)} chars"
            )
    elif module == "w4":
        from app.contracts import SourceRecord
        from app.export.validator import validate_report

        sources = [
            SourceRecord(
                id="demo-s1",
                session_id="demo",
                url="https://u.ae/en/business",
                title="UAE business portal",
                domain="u.ae",
                provider="canned",
            ),
            SourceRecord(
                id="demo-s2",
                session_id="demo",
                url="https://www.dmcc.ae/",
                title="DMCC setup",
                domain="dmcc.ae",
                provider="canned",
            ),
        ]
        report = "The e-trader licence is issued by DET [1]. Freelance permits cost AED 7,500 [3]. Also [2]."
        cleaned, stats = validate_report(report, sources)
        print(f"input : {report}")
        print(f"output: {cleaned}")
        print(f"stats : {json.dumps(stats)}")
    elif module == "w5":
        print("W5 demo: run `uvicorn app.main:app` after W4 lands, then open the UI.")
        print(
            "For now: evaluation stub -> python -m app.evaluation.run_eval --mode copilot"
        )
    else:
        print(f"unknown module {module}")


def _canned_pages():
    pages = []
    cache_dir = os.path.join(os.path.dirname(__file__), "canned_cache")
    manifest_path = os.path.join(cache_dir, "meta.json")
    if os.path.exists(manifest_path):
        entries = json.load(open(manifest_path, encoding="utf-8")).get("pages", [])
        for entry in entries[:4]:
            with open(
                os.path.join(cache_dir, entry["file"]),
                encoding="utf-8",
                errors="ignore",
            ) as fh:
                raw = fh.read()
            from app.retrieval.extract import extract_html

            title, markdown = extract_html(raw)
            if markdown:
                pages.append((title or entry.get("title", ""), markdown))
    return pages


def _fake_sources(count: int):
    from app.contracts import SourceRecord

    cache_dir = os.path.join(os.path.dirname(__file__), "canned_cache")
    entries = json.load(
        open(os.path.join(cache_dir, "meta.json"), encoding="utf-8")
    ).get("pages", [])
    return [
        SourceRecord(
            id=f"demo-s{n}",
            session_id="demo",
            url=entry["url"],
            title=entry.get("title", entry["url"]),
            domain=entry.get("domain", ""),
            provider="canned",
        )
        for n, entry in enumerate(entries[:count], start=1)
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="walking-skeleton demo")
    parser.add_argument(
        "--module",
        choices=["w2", "w3", "w4", "w5"],
        help="run one stream's standalone demo",
    )
    parser.add_argument(
        "--demo-controls",
        action="store_true",
        help="deterministic instruction/pause/resume/block demo",
    )
    parser.add_argument(
        "--fresh", action="store_true", help="delete research.db before the run"
    )
    args = parser.parse_args()
    if args.fresh and os.path.exists("research.db"):
        os.remove("research.db")
    if args.module:
        asyncio.run(run_module(args.module))
    else:
        asyncio.run(run_default(fresh=args.fresh, with_controls=args.demo_controls))
