from __future__ import annotations

GOVERNMENT_DOMAINS: list[str] = [
    "u.ae",
    "dubai.ae",
    "dubaidet.gov.ae",
    "investindubai.gov.ae",
    "mohre.gov.ae",
    "gdrfad.gov.ae",
    "icp.gov.ae",
    "uaelegislation.gov.ae",
    "tax.gov.ae",
]

FREE_ZONE_AUTHORITY_DOMAINS: list[str] = [
    "dmcc.ae",
    "difc.ae",
    "dda.gov.ae",
]

ALLOWED_DOMAINS: list[str] = GOVERNMENT_DOMAINS + FREE_ZONE_AUTHORITY_DOMAINS

UNVERIFIED_FROM_BRIEF: dict[str, str] = {
    "det.ae": "DET's own website, press releases and WHOIS all use "
    "dubaidet.gov.ae. No evidence that det.ae is a DET site.",
    "moict.ae": "No such authority found. The federal industry ministry is "
    "MoIAT at moiat.gov.ae. Possibly a typo; ask the brief author.",
    "ardia.ae": "No matching UAE authority found in search results.",
}

PRIVATE_REGISTRAR_DOMAINS: list[str] = []

AUTHORITY_BONUS_GOVERNMENT = 1.0
AUTHORITY_BONUS_FREE_ZONE = 0.5


def host_of(url: str) -> str:
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host


def domain_matches(host: str, domain: str) -> bool:
    host = host.lower().rstrip(".")
    domain = domain.lower().lstrip(".").rstrip(".")
    return host == domain or host.endswith("." + domain)


def matching_domain(url: str, domains: list[str]) -> str | None:
    host = host_of(url)
    if not host:
        return None
    for d in sorted(domains, key=len, reverse=True):
        if domain_matches(host, d):
            return d
    return None


def is_allowed(url: str) -> bool:
    return matching_domain(url, ALLOWED_DOMAINS + PRIVATE_REGISTRAR_DOMAINS) is not None


domain_allowed = is_allowed


def authority_bonus(url: str) -> float:
    if matching_domain(url, GOVERNMENT_DOMAINS):
        return AUTHORITY_BONUS_GOVERNMENT
    if matching_domain(url, FREE_ZONE_AUTHORITY_DOMAINS):
        return AUTHORITY_BONUS_FREE_ZONE
    return 0.0
