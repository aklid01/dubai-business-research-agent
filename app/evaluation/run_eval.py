import argparse
import asyncio
import json
import os
import re
import time
from pathlib import Path

from app.config import get_settings

HERE = Path(__file__).parent
OUT = Path("artifacts/eval")
PRICE_IN, PRICE_OUT, IN_SHARE = 0.15, 0.60, 0.85
BLENDED = (IN_SHARE * PRICE_IN + (1 - IN_SHARE) * PRICE_OUT) / 1e6
STOP = set(
    [
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "are",
        "was",
        "has",
        "have",
        "will",
        "can",
        "you",
        "your",
        "not",
        "but",
        "into",
        "than",
        "then",
        "they",
        "their",
        "its",
        "any",
        "all",
        "per",
    ]
)
SPECIFIC = re.compile(
    r"AED\s?[\d,]+|\d+(?:\.\d+)?\s?%|\d+\s?(?:days?|weeks?|months?|years?)|\b20\d\d\b",
    re.IGNORECASE,
)
CITE = re.compile(r"\[\d{1,3}\]")


def toks(text: str) -> set[str]:
    return {
        w
        for w in re.findall(r"[a-z0-9]+", text.lower())
        if len(w) > 3 and w not in STOP
    }


def sentences(md: str) -> list[str]:
    out = []
    for line in md.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or re.fullmatch(r"[|\-:\s]+", line):
            continue
        line = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
        line = re.sub(
            r"([.!?])\s*((?:\[\d{1,3}\]\s*)+)",
            lambda m: " " + m.group(2).strip() + m.group(1) + " ",
            line,
        )
        out += [s for s in re.split(r"(?<=[.!?])\s+", line) if len(s.split()) >= 6]
    return out


def fact_hits(facts: list[str], units: list[str], threshold: float = 0.6) -> int:
    hits = 0
    for fact in facts:
        ft = toks(fact)
        if ft and any(len(ft & toks(u)) / len(ft) >= threshold for u in units):
            hits += 1
    return hits


def score(q: dict, text: str, cited_domains: set[str], cited_only: bool) -> dict:
    units = sentences(text)
    pool = [u for u in units if CITE.search(u)] if cited_only else units
    facts = q.get("expected_facts", [])
    h = fact_hits(facts, pool)
    specifics = [u for u in units for _ in SPECIFIC.findall(u)]
    expected = q.get("expected_domains", [])
    return {
        "citation_coverage": round(
            sum(bool(CITE.search(u)) for u in units) / len(units), 2
        )
        if units
        else 0.0,
        "fact_hits": f"{h}/{len(facts)}",
        "fact_hit_rate": round(h / len(facts), 2) if facts else None,
        "domain_hit": any(
            c == d or c.endswith("." + d) for c in cited_domains for d in expected
        ),
        "specifics": len(specifics),
        "specifics_uncited": sum(not CITE.search(u) for u in specifics),
    }


def patch_offline():
    os.environ["W3_DISCOVERY"] = "canned"


async def run_copilot(q: dict) -> dict:
    from app import llm
    from app.orchestrator.runner import runner

    store = runner.store
    llm.LAST_USAGE.update(tokens=0, calls=0)
    sid = store.create_session(q["question"])
    start, status = time.perf_counter(), "completed"
    try:
        await runner.run_session(sid)
    except Exception as exc:
        status = f"failed: {exc}"
    latency = time.perf_counter() - start
    report = store.get_report(sid)
    md = report["markdown"] if report else ""
    sources = store.list_sources(sid)
    cited = {int(n) for n in re.findall(r"\[(\d{1,3})\]", md)}
    domains = {sources[n - 1].domain for n in cited if 1 <= n <= len(sources)}
    tokens = llm.LAST_USAGE["tokens"]
    return {
        "text": md,
        "domains": domains,
        "latency": latency,
        "tokens": tokens,
        "cost": tokens * BLENDED,
        "sources": len(sources),
        "status": status,
        "cited_only": True,
    }


async def run_vanilla(q: dict) -> dict:
    s = get_settings()
    if s.fake_mode:
        return {
            "text": "",
            "domains": set(),
            "latency": 0,
            "tokens": 0,
            "cost": 0,
            "sources": 0,
            "status": "skipped (no Azure key / fake mode)",
            "cited_only": False,
        }
    import litellm

    start = time.perf_counter()
    r = await litellm.acompletion(
        model=f"azure/{s.azure_deployment}",
        api_base=s.azure_endpoint,
        api_key=s.azure_api_key,
        api_version=s.azure_api_version,
        messages=[{"role": "user", "content": q["question"]}],
    )
    u = r.usage
    return {
        "text": r.choices[0].message.content,
        "domains": set(),
        "latency": time.perf_counter() - start,
        "tokens": u.total_tokens,
        "cost": (u.prompt_tokens * PRICE_IN + u.completion_tokens * PRICE_OUT) / 1e6,
        "sources": 0,
        "status": "completed",
        "cited_only": False,
    }


def run_faq(q: dict) -> dict:
    start = time.perf_counter()
    faq = json.loads((HERE / "faq_baseline" / "faq.json").read_text(encoding="utf-8"))
    qt = toks(q["question"])

    def overlap(e):
        return len(qt & toks(e["question"] + " " + " ".join(e["keywords"])))

    best = max(faq, key=overlap)
    answered = bool(qt) and overlap(best) / len(qt) >= 0.3
    return {
        "text": best["answer"] if answered else "",
        "domains": {d for s in best["sources"] for d in [s["domain"]]}
        if answered
        else set(),
        "latency": time.perf_counter() - start,
        "tokens": 0,
        "cost": 0,
        "sources": len(best["sources"]) if answered else 0,
        "status": "answered" if answered else "no matching FAQ entry",
        "cited_only": False,
        "faq": answered,
    }


def summarize(rows: list[dict]) -> list[dict]:
    out = []
    for mode in ("copilot", "vanilla", "faq"):
        r = [
            x
            for x in rows
            if x["mode"] == mode
            and not x["status"].startswith("skipped")
            and not x["status"].startswith("failed")
            and x["status"] != "no matching FAQ entry"
        ]
        if not r:
            continue
        rates = [x["fact_hit_rate"] for x in r if x["fact_hit_rate"] is not None]
        out.append(
            {
                "mode": mode,
                "questions": len(r),
                "avg_citation_coverage": round(
                    sum(x["citation_coverage"] for x in r) / len(r), 2
                ),
                "avg_fact_hit_rate": round(sum(rates) / len(rates), 2)
                if rates
                else None,
                "avg_latency_s": round(sum(x["latency_s"] for x in r) / len(r), 1),
                "total_cost_usd": round(sum(x["cost_usd"] for x in r), 4),
                "uncited_specifics": sum(x["specifics_uncited"] for x in r),
            }
        )
    return out


def to_markdown(rows: list[dict], summary: list[dict]) -> str:
    lines = [
        "| question | mode | citation coverage | fact hits | latency (s) | cost (USD) |",
        "|---|---|---|---|---|---|",
    ]
    for x in rows:
        lines.append(
            f"| {x['id']} | {x['mode']} | {x['citation_coverage']:.0%} | {x['fact_hits']} | {x['latency_s']} | {x['cost_usd']} |"
        )
    lines += [
        "",
        "| mode | questions | avg citation coverage | avg fact hit rate | avg latency (s) | total cost (USD) | uncited specifics |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in summary:
        lines.append(
            f"| {s['mode']} | {s['questions']} | {s['avg_citation_coverage']:.0%} | {s['avg_fact_hit_rate']} | {s['avg_latency_s']} | {s['total_cost_usd']} | {s['uncited_specifics']} |"
        )
    return "\n".join(lines)


async def main_async(args):
    settings = get_settings()
    questions = json.loads(
        (HERE / "golden_questions.json").read_text(encoding="utf-8")
    )["questions"][: args.n]
    if args.mode == "copilot":
        from app.db import init_db

        init_db()
        if args.offline:
            patch_offline()
    print(
        f"mode={args.mode} questions={len(questions)} fake_mode={settings.fake_mode} offline={args.offline}"
    )
    if settings.fake_mode and args.mode == "copilot":
        print(
            "WARNING: fake mode (no Azure key): these numbers are for testing only, NOT for slides."
        )
    rows = []
    for q in questions:
        r = (
            run_faq(q)
            if args.mode == "faq"
            else await (run_copilot(q) if args.mode == "copilot" else run_vanilla(q))
        )
        sc = score(q, r["text"], r["domains"], r["cited_only"])
        rows.append(
            {
                "id": q["id"],
                "mode": args.mode,
                **sc,
                "latency_s": round(r["latency"], 2),
                "tokens": r["tokens"],
                "cost_usd": round(r["cost"], 5),
                "sources": r["sources"],
                "status": r["status"],
            }
        )
        print(
            f"  {q['id']}: cov={sc['citation_coverage']:.0%} facts={sc['fact_hits']} {r['latency']:.1f}s {r['status']}"
        )

    if rows and all(r["status"].startswith("skipped") for r in rows):
        print(
            "\nAll rows skipped (no Azure key). Nothing written. Put the integrator's .env next to app/ and rerun."
        )
        return
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "results.json"
    old = json.loads(path.read_text(encoding="utf-8"))["rows"] if path.exists() else []
    all_rows = [x for x in old if x["mode"] != args.mode] + rows
    summary = summarize(all_rows)
    path.write_text(
        json.dumps({"rows": all_rows, "summary": summary}, indent=2), encoding="utf-8"
    )
    (OUT / "results.md").write_text(to_markdown(all_rows, summary), encoding="utf-8")
    print(f"\nwrote {path} and {OUT / 'results.md'}\n")
    print(to_markdown(rows, summarize(rows)))


def main():
    p = argparse.ArgumentParser(description="evaluation runner")
    p.add_argument("--mode", choices=["copilot", "vanilla", "faq"], default="copilot")
    p.add_argument("--n", type=int, default=10)
    p.add_argument(
        "--offline",
        action="store_true",
        help="copilot only: canned_cache instead of live discovery",
    )
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
