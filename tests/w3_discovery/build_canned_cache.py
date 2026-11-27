from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _bootstrap

ROOT = _bootstrap.setup()

from app.discovery.canned import load_manifest, save_manifest
from app.discovery.domains import ALLOWED_DOMAINS, host_of, is_allowed, matching_domain
from app.retrieval.extract import extract
from app.retrieval.fetcher import canned_cache_dir, fetch_raw

SOURCES_FILE = Path(__file__).resolve().parent / "canned_sources.json"


def load_sources() -> list[dict]:
    return json.loads(SOURCES_FILE.read_text(encoding="utf-8"))["sources"]


def add_to_manifest(slug: str, meta: dict, tags: list[str]) -> None:
    pages = [p for p in load_manifest() if p.get("slug") != slug]
    pages.append(
        {
            "slug": slug,
            "url": meta["url"],
            "title": meta["title"],
            "domain": meta["domain"],
            "file": f"{slug}.html",
            "tags": tags,
            "fetched_at": meta["fetched_at"],
            "method": meta["method"],
            "sha256": meta["sha256"],
        }
    )
    save_manifest(pages)


def write_page(
    out_dir: Path,
    slug: str,
    url: str,
    final_url: str,
    html: str,
    method: str,
    http_status: int | None,
    tags: list[str] | None = None,
) -> dict:
    title, text = extract(html, final_url)
    if not text:
        raise ValueError("no readable text could be extracted from this page")
    raw = html.encode("utf-8")
    meta = {
        "url": url,
        "final_url": final_url,
        "title": title,
        "domain": matching_domain(url, ALLOWED_DOMAINS),
        "host": host_of(url),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": method,
        "http_status": http_status,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "extracted_chars": len(text),
    }
    (out_dir / f"{slug}.html").write_bytes(raw)
    (out_dir / f"{slug}.meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    add_to_manifest(slug, meta, tags or [])
    return meta


async def download_all(only: set[str], force: bool) -> int:
    out_dir = canned_cache_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = []
    for src in load_sources():
        slug, url = src["slug"], src["url"]
        if only and slug not in only:
            continue
        if not is_allowed(url):
            report.append(
                {
                    "slug": slug,
                    "url": url,
                    "result": "refused: not an allowed official domain",
                }
            )
            continue
        if (out_dir / f"{slug}.html").exists() and not force:
            report.append(
                {
                    "slug": slug,
                    "url": url,
                    "result": "already saved (use --force to refresh)",
                }
            )
            continue
        raw = await fetch_raw(url)
        if raw.status != "ok":
            report.append(
                {
                    "slug": slug,
                    "url": url,
                    "result": f"{raw.status}: {raw.error}",
                    "fix": f"save it from your browser, then run --import {slug} <file.html>",
                }
            )
            continue
        try:
            meta = write_page(
                out_dir,
                slug,
                url,
                raw.final_url,
                raw.html,
                "httpx-live-download",
                raw.http_status,
                src.get("tags"),
            )
            report.append(
                {
                    "slug": slug,
                    "url": url,
                    "result": "saved",
                    "title": meta["title"],
                    "chars": meta["extracted_chars"],
                }
            )
        except ValueError as e:
            report.append(
                {
                    "slug": slug,
                    "url": url,
                    "result": f"blocked: {e}",
                    "fix": f"save it from your browser, then run --import {slug} <file.html>",
                }
            )

    saved = len(load_manifest())
    for r in report:
        print(f"[{r['result'][:40]:40}] {r['slug']}")
        if "fix" in r:
            print(f"    -> {r['fix']}")
    (out_dir / "_build_report.json").write_text(
        json.dumps(
            {
                "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "results": report,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"\n{saved} page(s) listed in {out_dir / 'meta.json'} (W1's + yours). The brief asks for 8-12."
    )
    return 0 if saved else 1


def import_manual(slug: str, file_path: str) -> int:
    sources = {s["slug"]: s for s in load_sources()}
    if slug not in sources:
        print(
            f"Unknown slug {slug!r}. Add it to canned_sources.json first (with its real URL)."
        )
        return 2
    url = sources[slug]["url"]
    html = Path(file_path).expanduser().read_text(encoding="utf-8", errors="replace")
    out_dir = canned_cache_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        meta = write_page(
            out_dir,
            slug,
            url,
            url,
            html,
            "manual-browser-save",
            None,
            sources[slug].get("tags"),
        )
    except ValueError as e:
        print(f"Not saved: {e}")
        return 1
    print(f"Saved {slug}: {meta['title']!r} ({meta['extracted_chars']} chars of text)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--only", nargs="*", default=[], help="slugs to download")
    ap.add_argument(
        "--force", action="store_true", help="re-download pages already saved"
    )
    ap.add_argument(
        "--import",
        dest="manual",
        nargs=2,
        metavar=("SLUG", "HTML_FILE"),
        help="import a page you saved from your browser",
    )
    args = ap.parse_args()
    if args.manual:
        return import_manual(*args.manual)
    return asyncio.run(download_all(set(args.only), args.force))


if __name__ == "__main__":
    raise SystemExit(main())
