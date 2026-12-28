"""The backend of a busy app, for the walk that opens Bots while the rest is slow (spec
bots-open-at-once-w7kz): it stands between the page and the real backend, so that a slow
answer holds a connection of the browser as it does in the app (a route the spec holds
itself never reaches the browser's network, and takes no connection).

- what the app asks whether or not anybody looks (the runs, the plans, the fleet, the Brains,
  the pipeline runs, what needs the person, the counts in the nav, the tokens) is answered
  ``SLOW_S`` late, and so is the live question to a channel who a reply goes to;
- a chat's answer never ends: a word every ``BEAT_S``, until the page hangs up;
- everything else goes through as it is.

It binds 127.0.0.1 only and forwards to the one address it is given, one request a
connection. Usage: python relay.py --port N --to http://127.0.0.1:M
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import uuid
from urllib.parse import urlsplit

SLOW_S, BEAT_S = 6.0, 0.05
SLOW = re.compile(r"/api/(swarm-out/(runs|plans|fleet)|ddd/brains|pipelines|attention|bots/attention-count|"
                  r"system/tokens/usage|inbox/items/[^/]+/target)([/?]|$)")
WORDS = "The order plan has two open questions and one of them waits for a date.\n\n".split(" ")


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def _chat(writer: asyncio.StreamWriter, origin: str) -> None:
    """An answer that is still being written."""
    say = lambda event: writer.write(f"data: {json.dumps(event)}\n\n".encode())  # noqa: E731
    writer.write((f"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ncache-control: no-store\r\n"
                  f"access-control-allow-origin: {origin}\r\naccess-control-allow-credentials: true\r\n"
                  "connection: close\r\n\r\n").encode())
    say({"type": "session_start", "sessionId": str(uuid.uuid4())})
    n = 0
    while not writer.is_closing():
        say({"type": "text_delta", "text": WORDS[n % len(WORDS)] + " ", "block": 0})
        n += 1
        await writer.drain()
        await asyncio.sleep(BEAT_S)


async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, to: tuple[str, int]) -> None:
    out = None
    try:
        first, *lines = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")[:-2]
        method, path, _ = first.split(" ", 2)
        head = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines)}
        if method == "POST" and path.startswith("/api/chat/stream"):
            await reader.readexactly(int(head.get("content-length") or 0))
            await _chat(writer, head.get("origin", ""))
            return
        if method == "GET" and SLOW.match(path):
            await asyncio.sleep(SLOW_S)
        up, out = await asyncio.open_connection(*to)
        kept = [x for x in lines if x.partition(":")[0].strip().lower() not in ("connection", "keep-alive", "host")]
        name = head.get("host", "").rpartition(":")[0]        # the name the page used, the backend's own port
        out.write("\r\n".join([first, f"Host: {name}:{to[1]}", *kept, "Connection: close", "", ""]).encode("latin-1"))
        send = asyncio.ensure_future(_pipe(reader, out))      # its body, and that it hung up
        answer = asyncio.ensure_future(_pipe(up, writer))
        await asyncio.wait({send, answer}, return_when=asyncio.FIRST_COMPLETED)
        for t in (send, answer):
            t.cancel()
        await asyncio.gather(send, answer, return_exceptions=True)
    except (OSError, EOFError, ValueError):
        pass        # the page hung up, or sent no request
    finally:
        for w in (out, writer):
            if w is not None:
                w.close()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--to", required=True)
    args = ap.parse_args()
    url = urlsplit(args.to)
    to = (url.hostname or "127.0.0.1", url.port or 80)
    server = await asyncio.start_server(lambda r, w: _serve(r, w, to), "127.0.0.1", args.port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
