from real_urls import NOT_OFFICIAL, OFFICIAL

from app.contracts import SearchHit
from app.discovery.ranker import (
    RawHit,
    clean_url,
    dedupe_key,
    normalise_blocklist,
    rank_hits,
)


def raw(urls, query_index=0):
    return [
        RawHit(
            hit=SearchHit(url=u, title="", snippet="", provider="test-input"),
            query_index=query_index,
            position=i,
        )
        for i, u in enumerate(urls)
    ]


def test_non_official_removed_and_counted():
    urls = [NOT_OFFICIAL[0], OFFICIAL["u-ae-etrader-licence"], NOT_OFFICIAL[1]]
    res = rank_hits(raw(urls), max_results=8)
    assert [h.url for h in res.hits] == [clean_url(OFFICIAL["u-ae-etrader-licence"])]
    assert res.rejected_not_official == 2


def test_blocklist_removes_and_counts_by_domain():
    urls = [
        OFFICIAL["mohre-work-permit-overseas"],
        OFFICIAL["u-ae-etrader-licence"],
        OFFICIAL["mohre-temporary-work-permit"],
    ]
    res = rank_hits(raw(urls), blocked_domains=["mohre.gov.ae"], max_results=8)
    assert all("mohre" not in h.url for h in res.hits)
    assert res.rejected_blocked == 2
    assert res.blocked_by_domain == {"mohre.gov.ae": 2}


def test_blocklist_accepts_urls_and_www():
    assert normalise_blocklist(["https://www.mohre.gov.ae/en/x", " WWW.DMCC.AE "]) == [
        "mohre.gov.ae",
        "dmcc.ae",
    ]


def test_same_page_different_spellings_dedupes():
    base = OFFICIAL["gdrfad-green-visa-investor"]
    variants = [
        base,
        base + "/",
        base.replace("https://www.", "http://"),
        base + "?utm_source=newsletter&utm_medium=email",
        base + "#requirements",
    ]
    assert len({dedupe_key(v) for v in variants}) == 1
    res = rank_hits(raw(variants), max_results=8)
    assert len(res.hits) == 1
    assert res.duplicates_merged == 4


def test_clean_url_keeps_real_query_params():
    assert (
        clean_url("https://u.ae/en/page?id=1239&utm_campaign=x")
        == "https://u.ae/en/page?id=1239"
    )


def test_government_beats_free_zone_at_same_position():
    fz = OFFICIAL["dmcc-mainland-freezone-offshore"]
    gov = OFFICIAL["iid-company-setup-options"]
    res = rank_hits(raw([fz]) + raw([gov], query_index=1), max_results=8)
    assert res.hits[0].url == clean_url(gov)


def test_cap_and_reserve_for_substitution():
    urls = list(OFFICIAL.values())
    res = rank_hits(raw(urls), max_results=3)
    assert len(res.hits) == 3
    assert len(res.reserve) == len(urls) - 3
    assert not {h.url for h in res.hits} & {h.url for h in res.reserve}


def test_counts_payload_shape():
    res = rank_hits(
        raw([NOT_OFFICIAL[0], OFFICIAL["dda-freelancer-licence"]]),
        blocked_domains=["dda.gov.ae"],
    )
    c = res.counts()
    assert c["total_raw"] == 2 and c["kept"] == 0
    assert c["rejected_not_official"] == 1 and c["rejected_blocked"] == 1
