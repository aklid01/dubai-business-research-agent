import asyncio
import json

import httpx
import pytest
import pytest_asyncio

from app.api import routes_sessions
from app.main import app

TOPIC = "What licence do I need to sell products online as a freelancer in Dubai"


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", timeout=60
    ) as c:
        yield c


async def create(client, **body):
    r = await client.post("/api/sessions", json={"topic": TOPIC, **body})
    assert r.status_code == 201, r.text
    return r.json()["session_id"]


async def wait_task(sid):
    task = routes_sessions.get_task(sid)
    if task:
        await asyncio.wait_for(task, timeout=60)


def parse_sse(text):
    return [
        json.loads(line[6:])
        for line in text.splitlines()
        if line.startswith('data: {"seq"')
    ]


@pytest.mark.asyncio
async def test_create_start_state_report_pdf_roundtrip(client):
    sid = await create(client, constraints=["budget under AED 30,000"])
    state = (await client.get(f"/api/sessions/{sid}")).json()
    assert state["session"]["status"] == "created" and state["report"] is None

    assert (await client.post(f"/api/sessions/{sid}/start")).status_code == 202
    assert (await client.post(f"/api/sessions/{sid}/start")).status_code == 409
    await wait_task(sid)

    state = (await client.get(f"/api/sessions/{sid}")).json()
    assert state["session"]["status"] == "completed" and state["running"] is False
    assert len(state["questions"]) >= 4 and state["sources"] and state["claim_tables"]
    assert state["sources"][0]["n"] == 1
    assert state["report"]["pdf_ready"] is True
    assert set(state["export_stats"]) >= {
        "total",
        "resolved",
        "orphaned_stripped",
        "orphaned_rewritten",
    }

    r = await client.get(f"/api/sessions/{sid}/report")
    assert (
        r.status_code == 200
        and r.headers["content-type"].startswith("text/markdown")
        and "#" in r.text
    )
    r = await client.get(f"/api/sessions/{sid}/report.pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    assert (await client.post(f"/api/sessions/{sid}/start")).status_code == 409


@pytest.mark.asyncio
async def test_validation_and_404s(client):
    assert (await client.post("/api/sessions", json={"topic": "x"})).status_code == 422
    assert (await client.post("/api/sessions", json={})).status_code == 422
    assert (await client.get("/api/sessions/nope")).status_code == 404
    assert (await client.post("/api/sessions/nope/start")).status_code == 404
    assert (await client.get("/api/sessions/nope/events")).status_code == 404
    sid = await create(client)
    assert (await client.get(f"/api/sessions/{sid}/report")).status_code == 404
    assert (await client.get(f"/api/sessions/{sid}/report.pdf")).status_code == 404


@pytest.mark.asyncio
async def test_constraints_accepts_string(client):
    sid = await create(client, constraints="budget under AED 30k, free zone only")
    state = (await client.get(f"/api/sessions/{sid}")).json()
    assert state["session"]["constraints"] == ["budget under AED 30k", "free zone only"]


@pytest.mark.asyncio
async def test_control_validation(client):
    sid = await create(client)
    post = lambda body: client.post(f"/api/sessions/{sid}/controls", json=body)
    assert (await post({"type": "explode"})).status_code == 422
    assert (await post({"type": "instruction"})).status_code == 422
    assert (
        await post({"type": "instruction", "payload": "x" * 501})
    ).status_code == 422
    assert (await post({"type": "block"})).status_code == 422
    assert (await post({"type": "block", "payload": "not-a-source"})).status_code == 404
    assert (await post({"type": "resume"})).status_code == 409
    r = await post({"type": "instruction", "payload": "Focus on free-zone options"})
    assert r.status_code == 202 and r.json()["queued"] is True

    source = routes_sessions.store.upsert_source(
        sid, "https://u.ae/en/x", "UAE page", "u.ae", "canned"
    )
    r = await post({"type": "block", "payload": source.id})
    assert r.status_code == 202 and r.json()["payload"] == source.id


@pytest.mark.asyncio
async def test_pause_parks_runner_then_resume_completes(client):
    sid = await create(client)
    assert (
        await client.post(f"/api/sessions/{sid}/controls", json={"type": "pause"})
    ).status_code == 202
    await client.post(f"/api/sessions/{sid}/start")
    await wait_task(sid)

    state = (await client.get(f"/api/sessions/{sid}")).json()
    assert state["session"]["status"] == "paused" and state["running"] is False
    events = routes_sessions.store.list_events(sid)
    assert events[-1]["type"] == "session_paused"
    assert not any(e["type"] == "evidence_added" for e in events)
    parked_seq = events[-1]["seq"]
    await asyncio.sleep(0.5)
    assert routes_sessions.store.list_events(sid, parked_seq) == []
    assert (
        await client.post(f"/api/sessions/{sid}/controls", json={"type": "pause"})
    ).status_code == 409

    r = await client.post(f"/api/sessions/{sid}/controls", json={"type": "resume"})
    assert r.status_code == 202 and r.json()["respawned_runner"] is True
    await wait_task(sid)
    types = [e["type"] for e in routes_sessions.store.list_events(sid)]
    assert "session_resumed" in types and "export_done" in types
    assert routes_sessions.store.get_session(sid)["status"] == "completed"


@pytest.mark.asyncio
async def test_stop_while_paused_gives_partial_report_and_pdf_on_demand(client):
    sid = await create(client)
    await client.post(f"/api/sessions/{sid}/controls", json={"type": "pause"})
    await client.post(f"/api/sessions/{sid}/start")
    await wait_task(sid)
    r = await client.post(f"/api/sessions/{sid}/controls", json={"type": "stop"})
    assert r.status_code == 202
    await wait_task(sid)
    state = (await client.get(f"/api/sessions/{sid}")).json()
    assert (
        state["session"]["status"] == "stopped" and state["report"]["partial"] is True
    )
    r = await client.get(f"/api/sessions/{sid}/report.pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    assert (
        await client.post(f"/api/sessions/{sid}/controls", json={"type": "pause"})
    ).status_code == 409


@pytest.mark.asyncio
async def test_start_on_paused_session_resumes(client):
    sid = await create(client)
    await client.post(f"/api/sessions/{sid}/controls", json={"type": "pause"})
    await client.post(f"/api/sessions/{sid}/start")
    await wait_task(sid)
    assert (await client.post(f"/api/sessions/{sid}/start")).status_code == 202
    await wait_task(sid)
    assert routes_sessions.store.get_session(sid)["status"] == "completed"


@pytest.mark.asyncio
async def test_sse_delivers_at_least_5_event_types_and_closes(client):
    sid = await create(client)
    await client.post(f"/api/sessions/{sid}/start")
    await wait_task(sid)
    r = await client.get(f"/api/sessions/{sid}/events")
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "text/event-stream"
    )
    events = parse_sse(r.text)
    types = {e["type"] for e in events}
    assert len(types) >= 5, types
    assert {
        "plan_ready",
        "evidence_added",
        "analyze_done",
        "report_ready",
        "export_done",
    } <= types
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert all(set(e) == {"seq", "type", "payload", "ts"} for e in events)
    assert "event: end" in r.text

    half = seqs[len(seqs) // 2]
    later = parse_sse(
        (await client.get(f"/api/sessions/{sid}/events?after={half}")).text
    )
    assert later and later[0]["seq"] == half + 1
    later2 = parse_sse(
        (
            await client.get(
                f"/api/sessions/{sid}/events", headers={"Last-Event-ID": str(half)}
            )
        ).text
    )
    assert [e["seq"] for e in later2] == [e["seq"] for e in later]


@pytest.mark.asyncio
async def test_sse_heartbeat_on_idle_session():
    from app.api.sse import event_stream

    sid = routes_sessions.store.create_session("idle session")
    gen = event_stream(sid, poll=0.02, heartbeat=0.05)
    chunks = []
    try:

        async def collect():
            async for chunk in gen:
                chunks.append(chunk)
                if chunk.startswith(": ping"):
                    return

        await asyncio.wait_for(collect(), timeout=3)
    finally:
        await gen.aclose()
    assert ": ping\n\n" in chunks


@pytest.mark.asyncio
async def test_health_hides_secrets(client):
    body = (await client.get("/health")).json()
    assert body["status"] == "ok" and body["settings"]["azure_api_key"] in (
        "set",
        "unset",
    )


@pytest.mark.asyncio
async def test_placeholder_ui_served(client):
    r = await client.get("/")
    assert r.status_code == 200 and "Research Copilot" in r.text
