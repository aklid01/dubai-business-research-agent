from __future__ import annotations

import json
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "w2-regression.db"))

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app import llm
from app.config import get_settings
from app.contracts import Claim, ClaimTable, PlanOutput, SourceRecord
from app.export.validator import validate_report
from app.stages import planner, researcher, writer


def _resp(payload: dict, tokens: int = 50):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
        usage=SimpleNamespace(total_tokens=tokens),
    )


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def real_mode_env(monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "0")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    get_settings.cache_clear()


@pytest.fixture()
def fake_mode_env(monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "1")
    get_settings.cache_clear()


PAGE = (
    "# e-Trader licence\n\n"
    "The **Department of Economy and Tourism** issues the e‑Trader licence to UAE nationals and "
    "residents who sell goods online from home.\n\n"
    "The licence fee is AED 1,070 per year."
)


@pytest.mark.asyncio
async def test_same_source_for_two_questions_gets_distinct_evidence_ids(fake_mode_env):
    a = await researcher.extract("sess-q1", "Q1?", "sess-s1", "Page", PAGE)
    b = await researcher.extract("sess-q2", "Q2?", "sess-s1", "Page", PAGE)
    assert a and b
    assert not {e.id for e in a} & {e.id for e in b}


@pytest.mark.asyncio
async def test_runner_keeps_evidence_for_every_question(fake_mode_env):
    from app.db import init_db
    from app.orchestrator.runner import Runner
    from app.orchestrator.store import Store

    init_db()
    store = Store()
    session_id = store.create_session(
        "What licence do I need to sell products online as a freelancer in Dubai"
    )
    await Runner(store).run_session(session_id)
    questions = store.get_questions(session_id)
    assert questions
    with_evidence = [q for q in questions if store.list_evidence(q.id)]
    assert len(with_evidence) == len(questions)


@pytest.mark.asyncio
async def test_unverifiable_quotes_are_dropped(real_mode_env):
    payload = {
        "evidence": [
            {
                "finding": "DET issues the e-Trader licence to people selling online from home.",
                "quote": "The Department of Economy and Tourism issues the e-Trader licence to UAE nationals and residents",
                "relevance": 0.9,
            },
            {
                "finding": "The licence costs AED 500.",
                "quote": "The e-Trader licence costs only AED 500 per year",
                "relevance": 0.95,
            },
        ]
    }
    with patch("litellm.acompletion", AsyncMock(return_value=_resp(payload))):
        items = await researcher.extract(
            "q1", "Who issues the e-Trader licence?", "s1", "DET", PAGE
        )
    assert [e.finding for e in items] == [payload["evidence"][0]["finding"]]
    assert researcher.LAST_EXTRACT_STATS["dropped_unverified"] == 1


def test_quote_match_ignores_markdown_case_and_dash_variants():
    assert researcher.quote_in_page(
        "the department of economy and tourism issues the e-Trader licence", PAGE
    )
    assert not researcher.quote_in_page("AED 1,500 per year", PAGE)
    assert not researcher.quote_in_page("AED", PAGE)


SOURCES = [
    SourceRecord(
        id="s1",
        session_id="x",
        url="https://u.ae/a",
        title="UAE portal",
        domain="u.ae",
        provider="canned",
    ),
    SourceRecord(
        id="s2",
        session_id="x",
        url="https://www.dmcc.ae/",
        title="DMCC",
        domain="dmcc.ae",
        provider="canned",
    ),
]
TABLES = [
    ClaimTable(
        question_id="q1",
        question_text="What does the licence cost?",
        claims=[
            Claim(text="DET issues the e-Trader licence.", source_ids=["s1"]),
            Claim(
                text="Licence costs differ between DET and DMCC.",
                source_ids=["s1", "s2"],
                conflict=True,
                conflict_note="u.ae lists AED 1,070; DMCC packages start at AED 7,500.",
            ),
        ],
        coverage="answered",
    )
]


@pytest.mark.asyncio
async def test_writer_replaces_model_sources_and_conflicts_and_strips_orphans(
    real_mode_env,
):
    model_md = (
        "# Report\n\n**Objective:** x\n\n## Executive Summary\n\nDET issues it [1]. Fees vary [7].\n\n"
        "## What does the licence cost?\n\nDET issues the e-Trader licence [1]. Costs differ [1][2].\n\n"
        "## Sources\n\n[1] Wrong title - https://example.com\n[7] Made up - https://fake.example\n"
    )
    with patch(
        "litellm.acompletion", AsyncMock(return_value=_resp({"markdown": model_md}))
    ):
        report = await writer.write("x", TABLES, SOURCES)
    md = report.markdown
    assert "[7]" not in md and "fake.example" not in md and "Wrong title" not in md
    assert md.count("## Sources") == 1 and md.count("## Conflicts") == 1
    assert "Licence costs differ between DET and DMCC." in md.split("## Conflicts")[1]
    assert "[2] DMCC - https://www.dmcc.ae/ (canned)" in md
    assert "not legal" in md
    _, stats = validate_report(md, SOURCES)
    assert stats["orphaned_stripped"] == 0 and stats["orphaned_rewritten"] == 0


@pytest.mark.asyncio
async def test_writer_falls_back_to_template_when_llm_fails(real_mode_env, monkeypatch):
    monkeypatch.setattr(llm, "TRANSIENT_BACKOFF_S", 0)
    with patch("litellm.acompletion", AsyncMock(side_effect=TimeoutError("boom"))):
        report = await writer.write("Objective text", TABLES, SOURCES)
    assert "writer model call failed" in report.markdown
    assert "DET issues the e-Trader licence. [1]" in report.markdown
    assert "## Sources" in report.markdown


def test_executive_summary_trimmed_to_150_words():
    long_summary = " ".join(
        f"Sentence number {i} has exactly seven words [1]." for i in range(40)
    )
    md = f"# T\n\n## Executive Summary\n\n{long_summary}\n\n## Q1\n\nBody [1].\n"
    out = writer.finalize_report(md, [], SOURCES)
    summary = out.split("## Executive Summary")[1].split("## Q1")[0]
    assert 0 < len(summary.split()) <= 150
    assert "## Q1" in out and "Body [1]." in out


@pytest.mark.asyncio
async def test_planner_caps_constraints_and_dedupes_questions(real_mode_env):
    payload = {
        "objective": " Sell perfume online ",
        "constraints": ["a", "b", "c", "d"],
        "questions": ["Q1?", "Q2?", "Q3?", "Q4?", "Q1?"],
    }
    with patch("litellm.acompletion", AsyncMock(return_value=_resp(payload))):
        out = await planner.plan("perfume")
    assert isinstance(out, PlanOutput)
    assert out.constraints == ["a", "b", "c"]
    assert out.questions == ["Q1?", "Q2?", "Q3?", "Q4?"]


@pytest.mark.asyncio
async def test_llm_transport_errors_are_retried_then_raised_clearly(
    real_mode_env, monkeypatch
):
    monkeypatch.setattr(llm, "TRANSIENT_BACKOFF_S", 0)
    mock = AsyncMock(side_effect=[ConnectionError("reset"), _resp({"markdown": "ok"})])
    with patch("litellm.acompletion", mock):
        out = await llm.complete_json("s", "u", writer._ReportOut)
    assert out.markdown == "ok" and mock.await_count == 2

    with patch("litellm.acompletion", AsyncMock(side_effect=ConnectionError("down"))):
        with pytest.raises(RuntimeError, match="LLM call failed for _ReportOut"):
            await llm.complete_json("s", "u", writer._ReportOut)


@pytest.mark.asyncio
async def test_llm_without_credentials_raises_before_calling(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "")
    get_settings.cache_clear()
    mock = AsyncMock()
    with patch("litellm.acompletion", mock):
        with pytest.raises(RuntimeError, match="not configured"):
            await llm.complete_json("s", "u", writer._ReportOut)
    mock.assert_not_awaited()
