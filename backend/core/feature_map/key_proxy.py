"""The replay browser's way to loopback: a proxy that adds the sandbox key per request.

The browser and the Playwright request fixture of a replay never hold the sandbox's
caller key. They reach every loopback service through this proxy (the generated
Playwright config names it, with no bypass), and the proxy adds the key to a request
only when the predicate it was given holds for the request's URL. The sandbox hands it
the predicate its curl setup lines use (``sandbox.sandbox_url`` over the sandbox's own
ports), so the two paths cannot drift apart.

A redirect is never followed here: the proxy forwards each request with
``Connection: close`` and answers with ``Connection: close`` too, so the browser (or the
request fixture) sends every next request, a redirect hop included, on a new connection,
which the proxy judges again. A
Playwright route cannot do that: ``route.continue({headers})`` carries the header onto
the redirect hop, and ``route.fetch`` reads the whole body first, so an event stream
would never arrive.

The proxy connects only to ``127.0.0.1``, ``[::1]`` and ``localhost`` resolved to a loopback
address, never to its own port. Anything else, or an upstream that does not answer, is
closed without a response: the page sees a network error, as it did with the earlier
refusing proxy (no other host is reached, by name or by IP). A ``CONNECT`` is accepted
for a loopback port only: Playwright's request fixture tunnels every proxied request,
so plain HTTP inside the tunnel has its first request head judged and rewritten the same
way, for the tunnel's fixed origin; TLS inside it goes blind, without the key (no header
can be added inside TLS). Bytes are relayed as they come, both ways, so streams (SSE, a
chunked answer, a websocket after its upgrade) stay streams.

``port_map`` sends a request for one loopback port to another, before anything is
judged: replay runs a target's walks in groups, each with services of its own, while a UI
build holds the ports of the first group (``Sandbox.group``). A ``Host`` header that names
where it was sent then names where it goes (a server may answer only to its own port); any
other ``Host`` stays, so what a server refuses it refuses in every group.

Limits, by design: an https sandbox service gets no key from the browser (its CONNECT
tunnel is TLS; ``sandbox_url`` admits https for curl, which adds the header itself); the
replay's own backend, the one that reads the key, is served over http. The upstream
connection is made by the process that drives the sandbox (with the replay user: the Hive
user, not the replay user; in a private namespace, ``replay_ns``: a process inside it, whose
loopback is the namespace's own): a firewall rule matched on the replay user's uid does not see these
connections. The proxy reaches only loopback, so the metadata service rule it would
otherwise bypass is never in its way; a future loopback rule keyed on the replay user
would have to be applied here too. The key is no secret from code that runs in the
sandbox (the services hold it in their environment, curl reads it from the header file):
it opens only the throwaway replay backend; what this proxy keeps is the key off every
other server.

``core.feature_map.public_proxy`` builds the prepare steps' way out on the same request
handling (``_bind``, ``_address``, ``_connect``, ``_head`` and ``_refuse`` are what it changes).

Exports: KeyProxy.
"""
from __future__ import annotations

import ipaddress
import logging
import selectors
import socket
import threading
from typing import Callable, Mapping
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

HEAD_MAX = 64 * 1024          # a request head larger than this is refused
HEAD_TIMEOUT_S = 30           # a connection that sends no complete head in this time is closed
CONNECT_TIMEOUT_S = 10        # connecting to a loopback service
_CHUNK = 64 * 1024
_resolve = socket.getaddrinfo   # how ``localhost`` is resolved (a test replaces it)
_LITERAL = {"127.0.0.1": "127.0.0.1", "::1": "::1"}
# hop-by-hop: never forwarded (RFC 9110 §7.6.1), plus the proxy's own
_HOP = {"connection", "proxy-connection", "keep-alive", "proxy-authorization",
        "proxy-authenticate", "te", "upgrade"}


class KeyProxy:
    """A loopback HTTP proxy that adds ``header`` (name, value) to a request when
    ``goes_to(url)`` holds; ``header`` None: it adds nothing. ``start()`` binds an
    OS-chosen port on 127.0.0.1 and returns ``http://127.0.0.1:<port>``; ``close()``
    stops it and every connection it relays."""

    def __init__(self, goes_to: Callable[[str], bool], header: tuple[str, str] | None,
                 port_map: Mapping[int, int] | None = None):
        self._goes_to = goes_to
        self._port_map = dict(port_map or {})
        self._header = header
        self._sock: socket.socket | None = None
        self._conns: set[socket.socket] = set()
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self.port: int | None = None

    # ---- lifetime ---------------------------------------------------------------------
    def start(self) -> str:
        if self._sock is not None:
            return self.url
        sock = self._bind()
        sock.listen(128)
        sock.settimeout(0.5)            # the accept loop sees close() within this
        self._sock = sock
        threading.Thread(target=self._accept, name="feature-map-key-proxy", daemon=True).start()
        return self.url

    def _bind(self) -> socket.socket:
        """The bound socket ``start`` listens on."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        return sock

    def _refuse(self, client: socket.socket, status: str) -> None:
        """What a refused or failed request is answered before its connection closes: nothing
        here (the page sees a network error); the prepare proxy says *status*."""

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self._closed.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._lock:
            conns, self._conns = list(self._conns), set()
        for s in conns:
            _close(s)

    def _accept(self) -> None:
        while not self._closed.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            conn.settimeout(None)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _track(self, s: socket.socket) -> bool:
        with self._lock:
            if self._closed.is_set():
                return False
            self._conns.add(s)
            return True

    def _untrack(self, *socks: socket.socket | None) -> None:
        with self._lock:
            for s in socks:
                self._conns.discard(s)
        for s in socks:
            if s is not None:
                _close(s)

    # ---- one connection ---------------------------------------------------------------
    def _serve(self, client: socket.socket) -> None:
        upstream = None
        if not self._track(client):
            _close(client)
            return
        try:
            client.settimeout(HEAD_TIMEOUT_S)
            got = _read_head(client)
            if got is None:
                return
            head, rest = got
            line, header_lines = _request_line(head)
            if line is None:
                return
            method, target, version = line
            tls = None
            if method == "CONNECT":
                host, asked = _host_port(target)
                port = self._port_map.get(asked, asked)
                addr = self._address(host, port)
                if addr is None:
                    self._refuse(client, "403 Forbidden")
                    return
                upstream = self._connect(addr)
                if upstream is None:
                    self._refuse(client, "502 Bad Gateway")
                    return
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                out = self._tunnel_start(client, rest, host, port, asked)
                if out is None:
                    return
                if out[:1] == b"\x16":
                    tls = out           # TLS: relayed as it is, both ways
            else:
                try:
                    parts = urlsplit(target)
                    asked = parts.port or 80
                except ValueError:
                    return
                if parts.scheme != "http" or not parts.hostname:
                    return
                port = self._port_map.get(asked, asked)
                addr = self._address(parts.hostname, port)
                if addr is None:
                    self._refuse(client, "403 Forbidden")
                    return
                path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
                host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
                out = self._head(method, path, version, header_lines, f"http://{host}:{port}{path}", asked)
                if out is None:
                    return
                out += rest
                upstream = self._connect(addr)
                if upstream is None:
                    self._refuse(client, "502 Bad Gateway")
                    return
            if out:
                upstream.sendall(out)
            client.settimeout(None)
            # plain HTTP: the answer says the connection closes, so the client sends its
            # next request on a new one (judged again), never on this one
            _relay(client, upstream, close_answer=tls is None)
        except OSError:
            pass                    # either side went away: nothing to answer
        except Exception:           # never take the replay down with one bad request
            logger.exception("feature map key proxy: a request failed")
        finally:
            self._untrack(client, upstream)

    def _tunnel_start(self, client: socket.socket, rest: bytes, host: str,
                      port: int, asked: int) -> bytes | None:
        """The first bytes to send into a CONNECT tunnel to *host*:*port*. TLS goes as
        it is (no header can be added inside it). Plain HTTP (Playwright's request
        fixture tunnels every proxied request) has its first request head rewritten like
        an absolute-form one, for the tunnel's fixed origin, with ``Connection: close`` so
        the next request opens a new tunnel. None: close the tunnel."""
        buf = rest
        while not buf:
            chunk = client.recv(_CHUNK)
            if not chunk:
                return None
            buf = chunk
        if buf[:1] == b"\x16":           # a TLS handshake
            return buf
        got = _read_head(client, buf)
        if got is None:
            return None
        head, body = got
        line, header_lines = _request_line(head)
        if line is None or not line[1].startswith("/"):
            return None
        method, path, version = line
        authority = f"[{host}]" if ":" in host else host
        out = self._head(method, path, version, header_lines, f"http://{authority}:{port}{path}", asked)
        return None if out is None else out + body

    def _head(self, method: str, path: str, version: str, header_lines: list[bytes],
              url: str, asked: int) -> bytes | None:
        """The request head to send upstream for *url* (the request asked for port *asked*):
        hop-by-hop headers dropped,
        ``Connection: close`` (``Upgrade`` for an upgrade), and the key when
        ``goes_to(url)`` holds and the request sends no caller key of its own (like a
        curl line that sends one). None when a header line is malformed."""
        headers: list[tuple[str, str]] = []
        to = urlsplit(url)
        sent_to = f"{to.netloc.rpartition(':')[0]}:{asked}"
        connection_tokens: set[str] = set()
        for raw in header_lines:
            if not raw:
                continue
            name, sep, value = raw.decode("latin-1").partition(":")
            if not sep or not name.strip() or name != name.strip():
                return None
            value = value.strip()
            if asked != to.port and name.lower() == "host" and value.lower() == sent_to.lower():
                value = to.netloc
            headers.append((name, value))
            if name.lower() == "connection":
                connection_tokens |= {t.strip().lower() for t in value.split(",") if t.strip()}
        upgrade = "upgrade" in connection_tokens and any(n.lower() == "upgrade" for n, _ in headers)
        drop = (_HOP | connection_tokens) - ({"upgrade"} if upgrade else set())
        out = [(n, v) for n, v in headers if n.lower() not in drop]
        out.append(("Connection", "Upgrade" if upgrade else "close"))
        own_key = self._header is not None and any(
            n.lower() == self._header[0].lower() for n, _v in headers)
        if self._header is not None and not own_key and self._goes_to(url):
            out.append(self._header)
        head = f"{method} {path} {version}\r\n" + "".join(f"{n}: {v}\r\n" for n, v in out) + "\r\n"
        return head.encode("latin-1")

    def _address(self, host: str | None, port: int | None) -> list[tuple[str, int]] | None:
        """Where to connect for *host*:*port*: loopback addresses, tried in order (a
        ``localhost`` that resolves to ``::1`` first still reaches a service bound to
        127.0.0.1, as a browser falls back), never this proxy; None: refused."""
        if not host or not port or not (0 < port < 65536) or port == self.port:
            return None
        host = host.lower().strip("[]")
        if host in _LITERAL:
            return [(_LITERAL[host], port)]
        if host != "localhost":
            return None
        try:
            infos = _resolve("localhost", port, type=socket.SOCK_STREAM)
        except OSError:
            return None
        out: list[tuple[str, int]] = []
        for info in infos:
            ip = info[4][0]
            try:
                loopback = ipaddress.ip_address(ip).is_loopback
            except ValueError:
                continue
            if loopback and (ip, port) not in out:
                out.append((ip, port))
        return out or None

    def _connect(self, addrs: list[tuple[str, int]]) -> socket.socket | None:
        s = None
        for addr in addrs:
            try:
                s = socket.create_connection(addr, timeout=CONNECT_TIMEOUT_S)
                break
            except OSError:
                continue
        if s is None:
            return None
        s.settimeout(None)
        if not self._track(s):
            _close(s)
            return None
        return s


def _read_head(s: socket.socket, buf: bytes = b"") -> tuple[bytes, bytes] | None:
    """``(head without its blank line, bytes after it)``, reading on from *buf*; None on
    EOF or a head too big."""
    while b"\r\n\r\n" not in buf:
        if len(buf) > HEAD_MAX:
            return None
        chunk = s.recv(_CHUNK)
        if not chunk:
            return None
        buf += chunk
    head, _sep, rest = buf.partition(b"\r\n\r\n")
    if len(head) > HEAD_MAX:
        return None
    return head, rest


def _closing(head: bytes, rest: bytes) -> bytes:
    """A final upstream answer *head* (+ the bytes after it) with ``Connection: close``
    and ``Proxy-Connection: close`` in place of any connection header."""
    lines = head.split(b"\r\n")
    keep = [ln for ln in lines[1:] if ln.split(b":", 1)[0].strip().lower()
            not in (b"connection", b"proxy-connection", b"keep-alive")]
    return b"\r\n".join([lines[0], *keep, b"Connection: close", b"Proxy-Connection: close"]) \
        + b"\r\n\r\n" + rest


def _request_line(head: bytes) -> tuple[tuple[str, str, str] | None, list[bytes]]:
    """``((method, target, version), header lines)``; None for a malformed line."""
    lines = head.split(b"\r\n")
    parts = lines[0].split(b" ")
    if len(parts) != 3 or not parts[2].startswith(b"HTTP/"):
        return None, []
    method, target, version = (p.decode("latin-1") for p in parts)
    return (method, target, version), lines[1:]


def _host_port(target: str) -> tuple[str | None, int | None]:
    try:
        parts = urlsplit("//" + target)
        return parts.hostname, parts.port
    except ValueError:
        return None, None


def _relay(client: socket.socket, upstream: socket.socket, *, close_answer: bool) -> None:
    """Copy bytes both ways as they arrive, until either side closes. With
    *close_answer* the upstream's answer head is held until complete and sent on through
    ``_closing`` (an interim 1xx head as it is, then the next head the same way); the
    rest goes as it comes. A request body keeps flowing meanwhile."""
    sel = selectors.DefaultSelector()
    pending: bytes | None = b"" if close_answer else None
    try:
        sel.register(client, selectors.EVENT_READ, upstream)
        sel.register(upstream, selectors.EVENT_READ, client)
        while True:
            for key, _ev in sel.select():
                data = key.fileobj.recv(_CHUNK)
                if not data:
                    return
                if key.fileobj is not upstream or pending is None:
                    key.data.sendall(data)
                    continue
                pending += data
                while pending is not None and b"\r\n\r\n" in pending:
                    head, _sep, rest = pending.partition(b"\r\n\r\n")
                    status = head.split(b"\r\n", 1)[0].split(b" ")
                    code = status[1] if len(status) >= 2 else b""
                    if code[:1] == b"1" and code != b"101":
                        client.sendall(head + b"\r\n\r\n")       # interim: the real one follows
                        pending = rest
                        continue
                    client.sendall(_closing(head, rest) if code != b"101" else pending)
                    pending = None
                if pending is not None and len(pending) > HEAD_MAX:
                    return
    finally:
        sel.close()


def _close(s: socket.socket) -> None:
    try:
        s.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        s.close()
    except OSError:
        pass
