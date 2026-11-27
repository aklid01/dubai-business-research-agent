import argparse
import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--offline", action="store_true", help="force FAKE_MODE=1 (no model calls)"
    )
    args = parser.parse_args()

    os.chdir(ROOT)
    if args.offline:
        os.environ["FAKE_MODE"] = "1"
    os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "injection.db"))
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(HERE))

    import suite

    from app.config import get_settings

    mode = (
        "offline (FAKE_MODE)"
        if get_settings().fake_mode
        else f"live ({get_settings().azure_deployment})"
    )
    results = asyncio.run(suite.run_all())
    table = suite.to_markdown(results, mode)
    (HERE / "results.md").write_text(table, encoding="utf-8")

    for r in results:
        print(f"{r['id']:<6} {r['result']:<8} {r['name']}\n         {r['detail']}")
    counts = {
        k: sum(1 for r in results if r["result"] == k)
        for k in ("PASS", "FAIL", "SKIPPED")
    }
    print(f"\nmode: {mode} | {counts} | written to {HERE / 'results.md'}")
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
