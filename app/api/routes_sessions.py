import asyncio
import logging
import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from app.config import get_settings
from app.contracts import ControlCommand, ControlType, SessionStatus
from app.orchestrator.runner import runner
from app.orchestrator.store import Store

log = logging.getLogger("app.api")
router = APIRouter(prefix="/api/sessions", tags=["sessions"])
store = Store()

TERMINAL = {
    SessionStatus.completed.value,
    SessionStatus.stopped.value,
    SessionStatus.failed.value,
}

_TASKS: dict[str, asyncio.Task] = {}


class CreateSessionBody(BaseModel):
    topic: str = Field(min_length=3, max_length=500)
    constraints: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("topic")
    @classmethod
    def _topic(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("topic is too short")
        return v

    @field_validator("constraints", mode="before")
    @classmethod
    def _constraints(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            v = [p for chunk in v.split("\n") for p in chunk.split(",")]
        cleaned = [" ".join(str(c).split())[:200] for c in v]
        return [c for c in cleaned if c]


def is_running(session_id: str) -> bool:
    task = _TASKS.get(session_id)
    return task is not None and not task.done()


def spawn_run(session_id: str) -> asyncio.Task:
    task = asyncio.create_task(runner.run_session(session_id), name=f"run-{session_id}")
    _TASKS[session_id] = task

    def _done(t: asyncio.Task):
        if _TASKS.get(session_id) is t:
            _TASKS.pop(session_id, None)
        if not t.cancelled() and t.exception() is not None:
            log.error("session %s failed: %s", session_id, t.exception())

    task.add_done_callback(_done)
    return task


def get_task(session_id: str) -> asyncio.Task | None:
    return _TASKS.get(session_id)


def require_session(session_id: str) -> dict:
    try:
        return store.get_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"session {session_id} not found")


@router.post("", status_code=201)
async def create_session(body: CreateSessionBody):
    session_id = await asyncio.to_thread(
        store.create_session, body.topic, body.constraints
    )
    await asyncio.to_thread(
        store.append_event,
        session_id,
        "session_created",
        {"topic": body.topic, "constraints": body.constraints},
    )
    return {"session_id": session_id}


@router.post("/{session_id}/start", status_code=202)
async def start_session(session_id: str):
    session = await asyncio.to_thread(require_session, session_id)
    if is_running(session_id):
        raise HTTPException(status_code=409, detail="session is already running")
    if session["status"] in TERMINAL:
        raise HTTPException(
            status_code=409, detail=f"session is {session['status']}; create a new one"
        )
    if session["status"] == SessionStatus.paused.value:
        await asyncio.to_thread(
            store.push_control, session_id, ControlCommand(type=ControlType.resume)
        )
    spawn_run(session_id)
    return {"session_id": session_id, "status": "started"}


@router.get("/{session_id}")
async def get_state(session_id: str):
    return await asyncio.to_thread(_build_state, session_id)


@router.get("/{session_id}/report", response_class=PlainTextResponse)
async def get_report(session_id: str):
    await asyncio.to_thread(require_session, session_id)
    report = await asyncio.to_thread(store.get_report, session_id)
    if not report:
        raise HTTPException(status_code=404, detail="report not ready yet")
    return PlainTextResponse(
        report["markdown"], media_type="text/markdown; charset=utf-8"
    )


@router.get("/{session_id}/report.pdf")
async def get_report_pdf(session_id: str):
    await asyncio.to_thread(require_session, session_id)
    report = await asyncio.to_thread(store.get_report, session_id)
    if not report:
        raise HTTPException(status_code=404, detail="report not ready yet")
    pdf_path = report.get("pdf_path") or ""
    if not pdf_path or not os.path.exists(pdf_path):
        from app.export.render import render
        from app.export.validator import validate_report

        sources = await asyncio.to_thread(store.list_sources, session_id)
        cleaned, _ = validate_report(report["markdown"], sources)
        out_dir = os.path.join(get_settings().artifacts_dir, session_id)
        pdf_path = await render(cleaned, sources, out_dir)
        await asyncio.to_thread(
            store.save_report,
            session_id,
            report["markdown"],
            pdf_path,
            report["partial"],
        )
    return FileResponse(
        pdf_path, media_type="application/pdf", filename=f"report-{session_id}.pdf"
    )


def _build_state(session_id: str) -> dict:
    session = require_session(session_id)
    questions = []
    for q in store.get_questions(session_id):
        questions.append(
            {
                "id": q.id,
                "idx": q.idx,
                "text": q.text,
                "status": q.status,
                "claim_table": q.claim_table,
            }
        )
    blocked_domains = set(store.get_blocked_domains(session_id))
    sources = []
    for n, s in enumerate(store.list_sources(session_id), start=1):
        item = s.model_dump()
        item["n"] = n
        item["blocked_domain"] = s.domain in blocked_domains
        sources.append(item)
    report = store.get_report(session_id)
    events = store.list_events(session_id)
    return {
        "session": session,
        "running": is_running(session_id),
        "questions": questions,
        "sources": sources,
        "claim_tables": [q["claim_table"] for q in questions if q["claim_table"]],
        "report": None
        if not report
        else {
            "markdown": report["markdown"],
            "partial": report["partial"],
            "pdf_ready": bool(report["pdf_path"])
            and os.path.exists(report["pdf_path"]),
            "pdf_url": f"/api/sessions/{session_id}/report.pdf",
            "markdown_url": f"/api/sessions/{session_id}/report",
        },
        "last_seq": events[-1]["seq"] if events else 0,
        "export_stats": next(
            (
                e["payload"].get("stats")
                for e in reversed(events)
                if e["type"] == "export_done"
            ),
            None,
        ),
    }
