from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _bootstrap

_bootstrap.setup()

from app.discovery.provider import DiscoveryError, search_detailed
from app.retrieval.fetcher import fetch

HERE = Path(__file__).resolve().parent
DEFAULT_QUERIES = json.loads(
    (HERE / "canned_sources.json").read_text(encoding="utf-8")
)["sample_queries"][:2]


async def run(queries: list[str], blocked: list[str], max_results: int) -> int:
    from app.discovery.canned import discovery_mode

    print(f"Mode: {discovery_mode().upper()}")
    print(f"Blocked domains: {blocked or 'none'}\n")
    try:
        report = await search_detailed(
            queries, "demo-session", max_results, blocked_domains=blocked
        )
    except DiscoveryError as e:
        print(
            f"Discovery failed: {e}\nTip: add TAVILY_API_KEY to .env, or run with --offline."
        )
        return 1

    for q in report.queries:
        print(
            f"query: {q.query!r}  provider={q.provider_used}  raw={q.raw_count}  errors={q.errors or '-'}"
        )
    c = report.counts
    print(
        f"\nraw hits {c['total_raw']} | not official {c['rejected_not_official']} | "
        f"blocked {c['rejected_blocked']} {c['blocked_by_domain'] or ''} | duplicates {c['duplicates_merged']} | "
        f"kept {c['kept']} | reserve {c['reserve']}\n"
    )
    for i, h in enumerate(report.hits, 1):
        print(f"{i:>2}. [{h.provider}] {h.title[:70]}\n    {h.url}")

    candidates = report.hits + report.reserve
    if not candidates:
        print("\nNo official hits to fetch.")
        return 1
    print("\n--- fetch ---")
    for n, hit in enumerate(candidates):
        res = await fetch(hit.url)
        if res.status == "ok":
            if n > 0:
                print(
                    f"(substituted: used result #{n + 1} after {n} page(s) could not be fetched)"
                )
            print(f"status=ok  title={res.title!r}  chars={len(res.markdown)}\n")
            print(res.markdown[:800])
            return 0
        print(f"status={res.status}  error={res.error}  url={hit.url}  -> trying next")
    print("Every candidate page was blocked or failed.")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--query", action="append", help="override the 2 default queries (repeatable)"
    )
    ap.add_argument(
        "--block",
        action="append",
        default=[],
        help="domain to block, e.g. mohre.gov.ae",
    )
    ap.add_argument("--max", type=int, default=8)
    ap.add_argument("--offline", action="store_true", help="use canned_cache only")
    args = ap.parse_args()
    os.environ["W3_DISCOVERY"] = (
        "canned" if args.offline else os.getenv("W3_DISCOVERY", "live")
    )
    return asyncio.run(run(args.query or DEFAULT_QUERIES, args.block, args.max))


if __name__ == "__main__":
    raise SystemExit(main())
