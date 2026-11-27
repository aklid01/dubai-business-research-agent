import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.routes_sessions import (
    TERMINAL,
    is_running,
    require_session,
    spawn_run,
    store,
)
from app.contracts import ControlCommand, ControlType, SessionStatus

router = APIRouter(prefix="/api/sessions", tags=["controls"])

MAX_INSTRUCTION_CHARS = 500


class ControlBody(BaseModel):
    type: ControlType
    payload: str | None = None


@router.post("/{session_id}/controls", status_code=202)
async def post_control(session_id: str, body: ControlBody):
    session = await asyncio.to_thread(require_session, session_id)
    status = session["status"]
    if status in TERMINAL:
        raise HTTPException(
            status_code=409, detail=f"session is {status}; controls no longer apply"
        )

    payload = (body.payload or "").strip() or None
    if body.type == ControlType.instruction:
        if not payload:
            raise HTTPException(
                status_code=422, detail="instruction needs payload text"
            )
        if len(payload) > MAX_INSTRUCTION_CHARS:
            raise HTTPException(
                status_code=422,
                detail=f"instruction longer than {MAX_INSTRUCTION_CHARS} chars",
            )
        payload = " ".join(payload.split())
    elif body.type == ControlType.block:
        if not payload:
            raise HTTPException(
                status_code=422, detail="block needs payload = source_id"
            )
        sources = await asyncio.to_thread(store.list_sources, session_id)
        if payload not in {s.id for s in sources}:
            raise HTTPException(
                status_code=404, detail=f"source {payload} not in session {session_id}"
            )
    elif body.type == ControlType.resume and status != SessionStatus.paused.value:
        raise HTTPException(status_code=409, detail=f"session is {status}, not paused")
    elif body.type == ControlType.pause and status == SessionStatus.paused.value:
        raise HTTPException(status_code=409, detail="session is already paused")
    else:
        payload = None

    cmd = ControlCommand(type=body.type, payload=payload)
    control_id = await asyncio.to_thread(store.push_control, session_id, cmd)

    respawned = False
    if (
        body.type in (ControlType.resume, ControlType.stop)
        and status == SessionStatus.paused.value
        and not is_running(session_id)
    ):
        spawn_run(session_id)
        respawned = True

    return {
        "control_id": control_id,
        "session_id": session_id,
        "type": cmd.type.value,
        "payload": cmd.payload,
        "queued": True,
        "respawned_runner": respawned,
    }
