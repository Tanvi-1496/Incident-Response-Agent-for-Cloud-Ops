"""Server-Sent Events: one stream per browser tab, resumable with Last-Event-ID."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from aegis.api.deps import Principal, current_principal
from aegis.events.bus import read_events

router = APIRouter(prefix="/api/v1", tags=["stream"])
_STREAM_ID = re.compile(r"^\d+-\d+$")


@router.get("/stream", summary="Live event stream (text/event-stream)")
async def stream(
    last_event_id: str | None = Header(default=None),
    incident: str | None = Query(default=None, description="Only events for this incident key"),
    _: Principal = Depends(current_principal),
) -> StreamingResponse:
    start = last_event_id if last_event_id and _STREAM_ID.match(last_event_id) else "$"

    async def gen() -> AsyncIterator[bytes]:
        yield b"retry: 3000\n: connected\n\n"
        async for eid, etype, data in read_events(start):
            if etype == "keepalive":
                yield b": keep-alive\n\n"
                continue
            if incident and data.get("incident") not in (None, incident):
                continue
            yield f"id: {eid}\nevent: {etype}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
