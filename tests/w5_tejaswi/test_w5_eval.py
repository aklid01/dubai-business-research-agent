import os

os.environ.setdefault("FAKE_MODE", "1")
from app.evaluation import run_eval as ev

Q = {
    "question": "What are the visa steps for sponsoring my first employee?",
    "expected_facts": [
        "work permit is processed through the Ministry of Human Resources and Emiratisation"
    ],
    "expected_domains": ["mohre.gov.ae"],
}


def test_fact_hit_needs_citation_for_copilot():
    txt = "The work permit is processed through the Ministry of Human Resources and Emiratisation."
    assert ev.score(Q, txt, set(), cited_only=True)["fact_hits"] == "0/1"
    assert (
        ev.score(Q, txt + " [1]", {"mohre.gov.ae"}, cited_only=True)["fact_hits"]
        == "1/1"
    )
    assert ev.score(Q, txt, set(), cited_only=False)["fact_hits"] == "1/1"


def test_citation_coverage_and_specifics():
    s = ev.score(
        Q,
        "The fee is AED 750 for this licence type here. [1]\nAnother plain sentence with no citation.",
        set(),
        True,
    )
    assert (
        s["citation_coverage"] == 0.5
        and s["specifics"] == 1
        and s["specifics_uncited"] == 0
    )


def test_faq_mode_answers_known_question():
    r = ev.run_faq(
        {"question": "What work permits do employees of a Dubai company need?"}
    )
    assert r["faq"] and "mohre.gov.ae" in r["domains"]
