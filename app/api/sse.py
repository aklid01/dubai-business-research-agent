import asyncio
import json
import time

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.api.routes_sessions import TERMINAL, require_session, store

router = APIRouter(tags=["sse"])

POLL_SECONDS = 0.5
HEARTBEAT_SECONDS = 15.0


def format_event(event: dict) -> str:
    return f"id: {event['seq']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


async def event_stream(
    session_id: str,
    after_seq: int = 0,
    request: Request | None = None,
    poll: float = POLL_SECONDS,
    heartbeat: float = HEARTBEAT_SECONDS,
):
    last_seq = after_seq
    last_beat = time.monotonic()
    yield "retry: 2000\n\n"
    while True:
        if request is not None and await request.is_disconnected():
            return
        events = await asyncio.to_thread(store.list_events, session_id, last_seq)
        for event in events:
            last_seq = event["seq"]
            yield format_event(event)
        if events:
            last_beat = time.monotonic()

        status = (await asyncio.to_thread(store.get_session, session_id))["status"]
        if status in TERMINAL:
            for event in await asyncio.to_thread(
                store.list_events, session_id, last_seq
            ):
                last_seq = event["seq"]
                yield format_event(event)
            yield f"event: end\ndata: {json.dumps({'status': status, 'last_seq': last_seq})}\n\n"
            return

        if time.monotonic() - last_beat >= heartbeat:
            yield ": ping\n\n"
            last_beat = time.monotonic()
        await asyncio.sleep(poll)


@router.get("/api/sessions/{session_id}/events")
async def stream_events(
    session_id: str,
    request: Request,
    after: int = Query(0, ge=0),
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
):
    await asyncio.to_thread(require_session, session_id)
    after_seq = after
    if last_event_id and last_event_id.isdigit():
        after_seq = max(after_seq, int(last_event_id))
    return StreamingResponse(
        event_stream(session_id, after_seq, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
