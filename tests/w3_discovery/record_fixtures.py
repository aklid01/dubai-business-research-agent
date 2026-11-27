from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _bootstrap

_bootstrap.setup()

from app.discovery.duckduckgo import DuckDuckGoProvider, with_site_hint
from app.discovery.provider import ProviderError
from app.discovery.tavily import TavilyProvider, build_payload

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"


async def main() -> int:
    FIXTURES.mkdir(exist_ok=True)
    queries = json.loads((HERE / "canned_sources.json").read_text(encoding="utf-8"))[
        "sample_queries"
    ]
    now = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    ok = 0
    for i, q in enumerate(queries, 1):
        try:
            data = await TavilyProvider().fetch_raw(q, 10)
            (FIXTURES / f"tavily_{i}.json").write_text(
                json.dumps(
                    {
                        "recorded_at": now(),
                        "query": q,
                        "request_body": build_payload(q, 10),
                        "response": data,
                    },
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            print(f"tavily  {i}: {len(data.get('results', []))} results  ({q})")
            ok += 1
        except ProviderError as e:
            print(f"tavily  {i}: FAILED {e}")
        try:
            sent = with_site_hint(q)
            html = await DuckDuckGoProvider().fetch_html(sent)
            (FIXTURES / f"ddg_{i}.html").write_text(html, encoding="utf-8")
            (FIXTURES / f"ddg_{i}.meta.json").write_text(
                json.dumps({"recorded_at": now(), "query_sent": sent}, indent=2),
                encoding="utf-8",
            )
            print(f"ddg     {i}: saved {len(html)} bytes")
            ok += 1
        except ProviderError as e:
            print(f"ddg     {i}: FAILED {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
