import json
from pathlib import Path

_SOURCES = json.loads(
    (Path(__file__).resolve().parent / "canned_sources.json").read_text(
        encoding="utf-8"
    )
)["sources"]

OFFICIAL = {s["slug"]: s["url"] for s in _SOURCES}

NOT_OFFICIAL = [
    "https://www.propertyfinder.ae/blog/e-trader-licence-dubai",
    "https://www.shuraa.com/dubai-e-trader-license",
    "https://www.khaleejtimes.com/life-and-living/dubai-trade-licence",
    "https://bestaxca.com/e-trader-license-dubai/",
    "https://www.meydanfz.ae/business-registration-freezone-mainland-offshore/",
]

OFFICIAL_BUT_NOT_LISTED = [
    "https://moiat.gov.ae/en/contact-us",
]
