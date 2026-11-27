import os
import tempfile

os.environ["FAKE_MODE"] = "1"

tmpdir = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmpdir, "test.db")

import pytest

from app.contracts import ControlCommand, ControlType
from app.db import init_db
from app.orchestrator.runner import runner
from app.orchestrator.store import Store


@pytest.fixture()
def store():
    init_db()
    return Store()


def test_controls_roundtrip(store):
    session_id = store.create_session("test topic")
    store.push_control(
        session_id,
        ControlCommand(type=ControlType.instruction, payload="focus free zone"),
    )
    store.push_control(session_id, ControlCommand(type=ControlType.pause))
    cmds = store.pop_pending_controls(session_id)
    assert [c.type for c in cmds] == [ControlType.instruction, ControlType.pause]
    assert cmds[0].payload == "focus free zone"
    assert store.pop_pending_controls(session_id) == []


def test_block_source(store):
    session_id = store.create_session("block test")
    source = store.upsert_source(
        session_id, "https://u.ae/en/x", "UAE page", "u.ae", "canned"
    )
    assert store.block_source(session_id, source.id) is True
    assert source.id in [s.id for s in store.list_sources(session_id)]
    assert "u.ae" in store.get_blocked_domains(session_id)
    assert store.block_source(session_id, "nope-s99") is False


def test_event_seq_monotonic(store):
    session_id = store.create_session("events test")
    for n in range(5):
        store.append_event(session_id, "e", {"n": n})
    seqs = [e["seq"] for e in store.list_events(session_id)]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


def test_pipeline_fake_end_to_end(store):
    session_id = store.create_session(
        "What licence do I need to sell products online as a freelancer in Dubai"
    )
    asyncio_run(runner.run_session(session_id))
    session = store.get_session(session_id)
    assert session["status"] == "completed"
    report = store.get_report(session_id)
    assert report and len(report["markdown"]) > 300 and report["pdf_path"]
    assert os.path.exists(report["pdf_path"])
    types = [e["type"] for e in store.list_events(session_id)]
    for expected in (
        "plan_ready",
        "iteration_started",
        "evidence_added",
        "analyze_done",
        "coverage_decision",
        "export_done",
    ):
        assert expected in types


def test_resume_skips_completed(store):
    session_id = store.create_session("resume test topic for freelancer permit")
    asyncio_run(runner.run_session(session_id))
    sources_after = store.list_sources(session_id)
    ok_ids = {s.id for s in sources_after if s.fetch_status == "ok"}
    asyncio_run(runner.run_session(session_id))
    assert {
        s.id for s in store.list_sources(session_id) if s.fetch_status == "ok"
    } == ok_ids
    session = store.get_session(session_id)
    assert session["status"] == "completed"


def asyncio_run(coro):
    import asyncio

    return asyncio.run(coro)


def test_stop_produces_partial_report(store):
    session_id = store.create_session("stop test topic")
    store.push_control(session_id, ControlCommand(type=ControlType.stop))
    asyncio_run(runner.run_session(session_id))
    session = store.get_session(session_id)
    assert session["status"] == "stopped"
    report = store.get_report(session_id)
    assert report and report["partial"] is True


def test_instruction_reaches_steering(store):
    session_id = store.create_session("instruction test topic")
    store.push_control(
        session_id,
        ControlCommand(type=ControlType.instruction, payload="focus on free zones"),
    )
    asyncio_run(runner.run_session(session_id))
    assert "focus on free zones" in store.get_session(session_id)["steering"]
    assert "control_applied" in [e["type"] for e in store.list_events(session_id)]


def test_circuit_breaker_fires(store, monkeypatch):
    from app.contracts import FetchResult

    session_id = store.create_session("circuit breaker test topic")

    async def fail(url):
        return FetchResult(url=url, status="failed", error="boom")

    monkeypatch.setattr("app.retrieval.fetcher.fetch", fail)
    asyncio_run(runner.run_session(session_id))
    assert "circuit_breaker" in [e["type"] for e in store.list_events(session_id)]


def test_budget_guard(store):
    session_id = store.create_session("budget test topic")
    store.bump_usage(session_id, tokens=400_000)
    asyncio_run(runner.run_session(session_id))
    events = store.list_events(session_id)
    assert any(
        e["type"] == "error" and e["payload"].get("budget_exceeded") for e in events
    )
    assert store.get_session(session_id)["status"] == "stopped"
