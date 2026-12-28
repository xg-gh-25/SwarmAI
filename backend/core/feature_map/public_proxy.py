"""The one way out of a replay's private network, open only while its prepare steps run.

A replay in a private namespace (``core.feature_map.replay_ns``) has no network but its own
loopback, and its prepare steps (``npm ci``, ``uv sync``) download packages. This proxy runs
OUTSIDE the namespace, in the process that started the replay, and listens on a unix socket
bound into it; a relay inside (``Relay``) gives the prepare steps a loopback TCP port for it,
named to them alone in ``HTTPS_PROXY`` / ``HTTP_PROXY``. It is closed before any service of
the replay starts.

It connects to **public addresses only**, for the code it serves is the repo under test: it
resolves the name itself, once, and refuses the request when any address of the answer is
loopback, link-local (the metadata service), private, unique-local, shared (100.64/10),
multicast, reserved or unspecified, also when such an address is wrapped in an IPv6 one
(``refusal``); then it connects to the addresses it checked, never to the name again (a second
lookup could answer differently). An address that turns out to be this machine's own is
refused too. ``CONNECT`` (every https download) and plain ``GET`` / ``HEAD``; a refused
request is answered 403, and ``refused`` keeps what was asked, for the replay's reason.

Not decided here: which public hosts (a package registry is the repo's own choice), and a
machine whose internal services have public addresses. A machine that itself reaches the
internet only through a proxy has no way out here: its prepare steps fail as they would
offline.

Exports: PublicProxy, Relay, public_addresses, refusal.
"""
from __future__ import annotations

import ipaddress
import os
import socket
import sys
import threading
from pathlib import Path

from core.feature_map.key_proxy import KeyProxy, _close, _relay

_resolve = socket.getaddrinfo        # one lookup per request (a test replaces it)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_GLOBAL_V6 = ipaddress.ip_network("2000::/3")      # the only IPv6 range given out as public
#: public by its number, but a cloud platform's own service to the machines it hosts (Azure's
#: WireServer), never a package registry
_PLATFORM = {ipaddress.ip_address("168.63.129.16")}
_REFUSED_KEPT = 20


def _embedded(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address]:
    """The IPv4 addresses *ip* would reach through a mapping, a tunnel or a NAT64 gateway."""
    out = [a for a in (ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())) if a is not None]
    if ip in _NAT64:
        out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    if int(ip) >> 32 == 0:                          # ::a.b.c.d, the old "compatible" form
        out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return out


def refusal(address: str) -> str:
    """Why *address* (a literal) is not one the proxy may connect to; "" when it is public."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return f"{address} is not an address"
    if isinstance(ip, ipaddress.IPv6Address):
        for inner in _embedded(ip):
            why = refusal(str(inner))
            if why:
                return f"{address} stands for {why}"
        if ip.ipv4_mapped is not None or ip in _NAT64:     # only a way to write that address
            return ""
        if ip not in _GLOBAL_V6:                    # also site-local fec0::/10, which is "global" to ipaddress
            return f"{address}, which is not a public address"
    if (ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_multicast
            or ip.is_unspecified or ip.is_reserved or not ip.is_global or ip in _PLATFORM):
        return f"{address}, which is not a public address"
    return ""


def public_addresses(host: str, port: int) -> tuple[list[tuple[str, int]], str]:
    """``(addresses to connect to, "")`` for *host*, looked up once; ``([], why)`` when the
    name does not resolve or any of its addresses is not public."""
    try:
        infos = _resolve(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        return [], f"does not resolve ({exc})"
    out: list[tuple[str, int]] = []
    for info in infos:
        ip = str(info[4][0])
        why = refusal(ip)
        if why:
            return [], f"is {why}"
        if (ip, port) not in out:
            out.append((ip, port))
    return out, "" if out else "does not resolve"


class PublicProxy(KeyProxy):
    """``KeyProxy``'s request handling on a unix socket at *path* (a new file in a folder only
    the caller writes), to public addresses only and with no key. ``close()`` returns once no
    connection can be made or used any more."""

    def __init__(self, path: Path):
        super().__init__(lambda _url: False, None)
        self.path = Path(path)
        self.refused: list[str] = []

    def _bind(self) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        folder = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            # a socket's name holds about 100 bytes, less than many a temporary folder's path:
            # named through the folder's own handle instead
            name = (f"/proc/self/fd/{folder}/{self.path.name}" if sys.platform.startswith("linux")
                    else str(self.path))
            sock.bind(name)
        except BaseException:
            sock.close()
            raise
        finally:
            os.close(folder)
        return sock

    @property
    def url(self) -> str:
        return f"unix:{self.path}"

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)   # refused from now, not when accept wakes
            except OSError:
                pass
        super().close()

    def _refuse(self, client: socket.socket, status: str) -> None:
        client.sendall(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                       .encode("ascii"))

    def _address(self, host: str | None, port: int | None) -> list[tuple[str, int]] | None:
        if not host or not port or not 0 < port < 65536:
            return None
        found, why = public_addresses(host.strip("[]"), port)
        if why and len(self.refused) < _REFUSED_KEPT:
            self.refused.append(f"{host[:200]} {why}")
        return found or None

    def _connect(self, addrs: list[tuple[str, int]]) -> socket.socket | None:
        s = super()._connect(addrs)
        if s is None:
            return None
        try:
            own = s.getpeername()[0] == s.getsockname()[0]
        except OSError:
            own = True
        if own:                                # this machine's own public address
            self._untrack(s)
            return None
        return s

    def _head(self, method, path, version, header_lines, url, asked):
        if method not in ("GET", "HEAD"):
            return None
        return super()._head(method, path, version, header_lines, url, asked)


class Relay:
    """Inside the namespace: a loopback TCP port whose every connection is carried to the
    unix socket at *path*, byte for byte. ``start()`` returns ``http://127.0.0.1:<port>``."""

    def __init__(self, path: Path | str):
        self._path = str(path)
        self._sock: socket.socket | None = None

    def start(self) -> str:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        self._sock = sock
        threading.Thread(target=self._accept, args=(sock,), daemon=True).start()
        return f"http://127.0.0.1:{sock.getsockname()[1]}"

    def _accept(self, sock: socket.socket) -> None:
        while True:
            try:
                conn, _addr = sock.accept()
            except OSError:
                return
            threading.Thread(target=self._carry, args=(conn,), daemon=True).start()

    def _carry(self, conn: socket.socket) -> None:
        out = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            out.connect(self._path)
            _relay(conn, out, close_answer=False)
        except OSError:
            pass                               # the proxy is closed, or a side went away
        finally:
            _close(out)
            _close(conn)

    def reaches(self) -> bool:
        """Whether the proxy still takes a connection."""
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(5)
            s.connect(self._path)
            return True
        except OSError:
            return False
        finally:
            s.close()

    def close(self) -> None:
        if self._sock is not None:
            _close(self._sock)
