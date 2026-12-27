"""Swarm Out remote session routes (Host only): a dispatched Hive session, opened in a tab.

``/api/swarm-out/remote/{sid}/...`` (design docs/design/2026-10-29-swarm-out-hive-
session-tab.md §6):

- ``POST /{sid}/relay`` ``{"client_id"}`` — start (or join) the relay that republishes
  the Hive session's events into this daemon's ``/api/chat/events``; answers the
  session's state entry. ``DELETE /{sid}/relay`` ``{"client_id"}`` — drop that hold.
- ``/{sid}/<chat path>`` — the chat endpoints of ``core/swarm_out_remote.ROUTES``,
  forwarded to the session's Hive with its stored credentials. The body is rebuilt
  from the route's key list, no client header goes upstream, a redirect becomes 502,
  only a few response headers come back, a Hive error is passed as its status with a
  generic message, SSE events are cleaned (``clean_event``).

A run whose machine is gone or cannot be reached (an elastic round ends once it handed its
work back; an EC2 Hive may be stopped) is still readable: the message list then comes from
the conversation this machine keeps of the run (``core/hive_records.conversation``), and
the relay answers ``ended`` when the machine is closed for good, so the tab shows a line
instead of the input (``continued``: a correction went on in a later round's session).
Nothing is sent to a closed machine.

Every route: desktop mode only, and a write (POST / DELETE) needs
``Content-Type: application/json``; who may call each route is in
``core/swarm_out_ops`` (rows ``remote.*``), checked from the caller credential by
``core.caller_policy.ops_guard``: writing into a Hive session is the person's. Only a
session in this Host's dispatch log is reachable (``resolve_session``).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, AsyncIterator, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from core.caller_policy import ops_guard
from fastapi.responses import JSONResponse, Response, StreamingResponse

from core import swarm_out, swarm_out_relay
from core.carriers import registry
from core.swarm_out_remote import (
    ID_RE, MAX_BODY_BYTES, LineTooLong, RemoteError, build_body, build_query, clean_event, closed_for,
    filter_headers, iter_sse_lines, match_route, parse_data_line, read_capped, resolve_session,
)

logger = logging.getLogger(__name__)

STREAM_READ_TIMEOUT_S = 60   # the Hive's chat streams send a heartbeat every 15 s


async def _guard(request: Request) -> None:
    if os.environ.get("SWARMAI_MODE") == "hive":
        raise HTTPException(status_code=403, detail="Swarm Out is not available on a Hive")
    if request.method in ("POST", "DELETE"):
        ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise HTTPException(status_code=415, detail="a JSON request is required")


router = APIRouter(dependencies=[Depends(_guard), Depends(ops_guard)])


async def _json(request: Request) -> Any:
    raw = await request.body()
    if not raw:
        return None
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="request too large")
    try:
        return json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="the body must be JSON")


def _client_id(body: Any) -> str:
    cid = body.get("client_id") if isinstance(body, dict) else None
    if not isinstance(cid, str) or not ID_RE.match(cid):
        raise HTTPException(status_code=400, detail="client_id is required")
    return cid


class _OutOfReach(HTTPException):
    """The session's machine cannot be asked: ``ended``, it is closed for good (an elastic
    round over; 409: asking again changes nothing); else it may answer again (502).
    ``row``: the dispatch."""

    @classmethod
    def of(cls, row: dict[str, Any], exc: Exception) -> "_OutOfReach":
        from core.carriers.agentcore import RunEnded       # the carrier loads with its first run
        return cls(row, isinstance(exc, RunEnded))

    def __init__(self, row: dict[str, Any], ended: bool) -> None:
        super().__init__(409 if ended else 502, ENDED if ended else "the session's Hive is not reachable")
        self.row, self.ended = row, ended


ENDED = ("this run's machine closed after it handed its work back: nothing can be sent to it; "
         "send the run back from its card to continue")


#: what stands in front of a Hive that does not answer says (CloudFront before an EC2 Hive)
_NOT_ANSWERING = (502, 503, 504)


def _relay_up(sid: str) -> bool:
    """The session's events still come through: a request that failed was a hiccup, and what
    the tab holds is newer and fuller than the copy kept here."""
    return bool((swarm_out_relay.manager().state_entry(sid) or {}).get("relay_connected"))


async def _kept_page(row: dict[str, Any], sid: str, query: dict[str, str]) -> Optional[JSONResponse]:
    """The message list as the Hive answers it (routers/chat ``get_session_messages``),
    from the conversation kept here; None when none is kept."""
    from core import hive_records, permission_prompt
    from core.history_page import page_by_turns
    from routers.chat import _merge_consecutive_assistant_messages
    try:
        rows = await asyncio.to_thread(hive_records.conversation, str(row.get("dispatch_id") or ""))
    except ValueError:                       # not a dispatch id: nothing can be kept under it
        rows = []
    if not rows:
        return None
    rows = [{**r, "session_id": sid} for r in rows]

    async def fetch(n: Optional[int], cursor: Optional[str]) -> list[dict[str, Any]]:
        end = next((i for i, r in enumerate(rows) if r.get("id") == cursor), 0) if cursor else len(rows)
        return rows[max(0, end - n) if n else 0:end]

    def number(key: str) -> Optional[int]:
        v = query.get(key) or ""
        return int(v) if v.isdecimal() and int(v) > 0 else None
    cursor, turns = query.get("before_id"), number("turns")
    if turns:
        page, more = await page_by_turns(fetch, turns, cursor)
    else:
        page = await fetch(number("limit"), cursor)
        more = bool(page) and page[0] is not rows[0]
    data = _merge_consecutive_assistant_messages(page)
    permission_prompt.annotate(data, set())  # nothing waits any more: an open prompt reads "expired"
    return JSONResponse(data, headers={"X-Has-More": "1" if more else "0"})


async def _target(sid: str, write: bool) -> tuple[dict[str, Any], Any]:
    """The dispatch and the connection to a session this Host sent (through its carrier's
    ``connect``: the running Hive's record on EC2), unless the run is closed to
    this request (core/swarm_out_remote.closed_for: discarded runs to every request,
    accepted runs to writes)."""
    try:
        row = await resolve_session(sid)
    except RemoteError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    closed = await asyncio.to_thread(closed_for, row, write)
    if closed is not None:
        raise HTTPException(status_code=closed.status, detail=str(closed))
    try:
        handle = registry.handle_of(row)
        return row, await registry.carrier(handle.carrier).connect(handle)
    except swarm_out.SwarmOutError as e:
        raise _OutOfReach.of(row, e) from None


@router.post("/{sid}/relay")
async def start_relay(sid: str, request: Request) -> dict[str, Any]:
    client_id = _client_id(await _json(request))
    try:
        row, inst = await _target(sid, write=False)
        try:
            entry = await swarm_out_relay.manager().acquire(sid, client_id, inst)
        except RemoteError as e:
            raise HTTPException(status_code=e.status, detail=str(e))
        except (httpx.HTTPError, swarm_out.SwarmOutError) as e:     # a round that ended meanwhile
            raise _OutOfReach.of(row, e) from None
    except _OutOfReach as e:
        if not e.ended:
            if not _relay_up(sid):
                raise
            return {"session_id": sid, "state": swarm_out_relay.manager().state_entry(sid)}
        if await _kept_page(e.row, sid, {"limit": "1"}) is None:   # nothing left to show
            raise HTTPException(status_code=410, detail=str(e.detail))
        now = await asyncio.to_thread(swarm_out._with_rounds, e.row)
        return {"session_id": sid, "state": None, "ended": True, "continued": now.get("session_id") != sid}
    return {"session_id": sid, "state": entry}


@router.delete("/{sid}/relay")
async def stop_relay(sid: str, request: Request) -> dict[str, Any]:
    client_id = _client_id(await _json(request))
    if not ID_RE.match(sid):
        raise HTTPException(status_code=404, detail="not found")
    await swarm_out_relay.manager().release(sid, client_id)
    return {"session_id": sid, "released": True}


def _status_error(status: int) -> JSONResponse:
    """A Hive's non-2xx answer, without its body (it is the Hive's text)."""
    if 300 <= status < 400:
        return JSONResponse({"detail": "the Hive answered with a redirect"}, status_code=502)
    return JSONResponse({"detail": f"the Hive answered {status}"}, status_code=status)


@router.api_route("/{sid}/{path:path}", methods=["GET", "POST", "DELETE"])
async def proxy(sid: str, path: str, request: Request):
    try:
        route, upstream = match_route(request.method, path, sid)
        query = build_query(route, request.query_params)
        body = build_body(route, await _json(request), sid) if route.body else None
    except RemoteError as e:
        raise HTTPException(status_code=e.status, detail=str(e))

    async def out_of_reach(e: _OutOfReach) -> JSONResponse:
        """The kept conversation for the message list (not while the session is followed
        live); anything else is refused."""
        reads = route.template == "chat/sessions/{sid}/messages" and (e.ended or not _relay_up(sid))
        kept = await _kept_page(e.row, sid, query) if reads else None
        if kept is None:
            raise e
        return kept
    try:
        row, inst = await _target(sid, write=request.method != "GET")
    except _OutOfReach as e:
        return await out_of_reach(e)

    if not route.stream:
        try:
            async with registry.client_for(inst) as client:
                async with client.stream(request.method, upstream, params=query or None,
                                         json=body if route.body else None) as r:
                    if r.status_code in _NOT_ANSWERING:
                        raise swarm_out.SwarmOutError(f"the Hive answered {r.status_code}")
                    if r.status_code >= 300:
                        return _status_error(r.status_code)
                    content = await read_capped(r, MAX_BODY_BYTES)
                    headers = filter_headers(r.headers)
                    status = r.status_code
        except RemoteError as e:
            return JSONResponse({"detail": str(e)}, status_code=e.status)
        except (httpx.HTTPError, swarm_out.SwarmOutError) as e:
            # a Hive listed as running that does not answer, or a round that ended meanwhile
            return await out_of_reach(_OutOfReach.of(row, e))
        return Response(content=content, status_code=status, headers=headers)

    try:
        # an elastic round that ended refuses here, before anything is sent
        client = registry.client_for(inst, httpx.Timeout(swarm_out.HTTP_TIMEOUT_S, read=STREAM_READ_TIMEOUT_S))
    except swarm_out.SwarmOutError as e:
        raise _OutOfReach.of(row, e) from None
    try:
        upstream_req = client.build_request(request.method, upstream, json=body)
        r = await client.send(upstream_req, stream=True)
    except (httpx.HTTPError, swarm_out.SwarmOutError) as e:
        await client.aclose()
        raise _OutOfReach.of(row, e) from None
    if r.status_code != 200:
        await r.aclose()
        await client.aclose()
        return _status_error(r.status_code)
    # what the person does in the run's Hive tab is the person's decision on the run,
    # one entry of its record (design 2026-11-02-hive-run-decision-record §3); only the
    # person reaches a write here (ops_guard: the remote.write rows are the person's)
    _PERSON_STEP = {"chat/stream": ("said", "message"), "chat/answer-question": ("answer_wait", "answer"),
                    "chat/cmd-permission-continue": ("answer_wait", "approval")}
    step = _PERSON_STEP.get(route.template) if request.method == "POST" else None
    if step:
        import asyncio
        from core import swarm_out_record
        did = await asyncio.to_thread(swarm_out.dispatch_of_session, sid)
        if did:
            # one small entry per message: no facts (a chatty session must not grow the
            # record by a snapshot per message)
            await asyncio.to_thread(swarm_out_record.append_quietly, did, "person", step[0], "", None,
                                    step[0], {"kind": step[1]}, {})

    async def events() -> AsyncIterator[str]:
        try:
            async for line in iter_sse_lines(r.aiter_bytes()):
                if line.strip() == "data: [DONE]":
                    yield "data: [DONE]\n\n"
                    continue
                ev = parse_data_line(line)
                if ev is None:
                    continue
                clean = clean_event(ev, sid, post_stream=True)
                if clean is not None:
                    yield f"data: {json.dumps(clean)}\n\n"
        except LineTooLong:
            logger.warning("swarm_out_remote: a Hive line over the cap closed %s", sid[:8])
        except httpx.HTTPError as exc:
            logger.info("swarm_out_remote: upstream stream for %s ended (%s)", sid[:8], type(exc).__name__)
        except Exception as exc:  # noqa: BLE001 — Hive data ends this stream, not the daemon
            logger.warning("swarm_out_remote: upstream stream for %s failed (%s)", sid[:8], type(exc).__name__)
        finally:
            await r.aclose()
            await client.aclose()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
