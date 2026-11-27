from real_urls import NOT_OFFICIAL, OFFICIAL, OFFICIAL_BUT_NOT_LISTED

from app.discovery import domains as d


def test_every_canned_source_is_on_an_allowed_domain():
    for slug, url in OFFICIAL.items():
        assert d.is_allowed(url), slug


def test_subdomain_and_www_pass():
    assert d.domain_matches("www.dubaidet.gov.ae", "dubaidet.gov.ae")
    assert d.domain_matches("alsaada.gdrfad.gov.ae", "gdrfad.gov.ae")
    assert d.domain_matches("u.ae", "u.ae")


def test_lookalike_hosts_do_not_pass():
    assert not d.domain_matches("evilu.ae", "u.ae")
    assert not d.domain_matches("notdmcc.ae", "dmcc.ae")
    assert not d.domain_matches("u.ae.example.com", "u.ae")


def test_non_official_pages_are_rejected():
    for url in NOT_OFFICIAL + OFFICIAL_BUT_NOT_LISTED:
        assert not d.is_allowed(url), url


def test_unverified_brief_domains_are_not_allowed():
    for dom in d.UNVERIFIED_FROM_BRIEF:
        assert dom not in d.ALLOWED_DOMAINS


def test_government_ranks_above_free_zone():
    gov = d.authority_bonus(OFFICIAL["mohre-work-permit-overseas"])
    fz = d.authority_bonus(OFFICIAL["dmcc-mainland-freezone-offshore"])
    assert gov > fz > 0
    assert d.authority_bonus(NOT_OFFICIAL[0]) == 0


def test_tax_authority_allowed():
    assert d.is_allowed(
        "https://tax.gov.ae/en/services/corporate.tax.registration.aspx"
    )


def test_every_saved_page_is_on_an_allowed_domain():
    from app.discovery.canned import load_manifest

    for entry in load_manifest():
        assert d.is_allowed(entry["url"]), entry["url"]


def test_skeleton_name_domain_allowed():
    assert d.domain_allowed("https://www.mohre.gov.ae/en/home.aspx")
