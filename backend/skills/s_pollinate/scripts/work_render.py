#!/usr/bin/env python3
"""Render a Pollinate work with the pinned Chromium of SwarmAI's browser runtime.

This module is the renderer behind ``work.py render`` and ``work.py cut``. It
turns a work's source (one HTML file plus its local files) into the fixed
outputs of design section 13.2:

* ``deck.html``: one self-contained file. Every stylesheet, image, script and
  font is inlined, so it opens offline and every slide shows with JavaScript
  off. A print style gives one page per slide.
* ``deck.pdf``: printed from ``deck.html``, one page per slide.
* ``slides/NN-<id>.png``: one PNG per slide at the canvas size.
* ``text-layer/NN-<id>.json`` and ``text-layer/NN-<id>.png`` (when the caller asks for the
  text layer, for the editable PPTX export): the slide's measured text blocks and a picture
  of the slide with that text hidden (``TEXT_LAYER_JS``).
* ``poster.png`` (and ``poster@<w>x<h>.png``) for a poster, ``page.png`` and
  ``page.html`` for a page, ``copy.md`` for copy.
* ``sheet.jpg``: a contact sheet of all slides with page number and id.

Slide numbers: a deck marks where they go (``data-slide-number``,
``data-slide-total``) and the renderer writes them into the rendered copy
(``number_slides``), so a slide's source never holds its own number. Each slide's
"look" (its picture with those numbers hidden) is in ``outputs["looks"]``.

Fonts: the first time a remote stylesheet (a web-font CSS) is linked, the CSS
and its font files are downloaded into the font cache
(``$POLLINATE_FONT_CACHE``, else ``$SWARM_DATA_DIR/cache/fonts``, else
``~/.swarm-ai/cache/fonts``) and rewritten to local files. Only the @font-face
rules whose unicode-range covers a character of the page are inlined
(``drop_unused_faces``), and each inlined font file is cut to the glyphs the page draws
(``subset_font``, fontTools; the whole file without it). Later renders read the cache. The font files are fetched
concurrently, and each is kept as soon as it is complete, so a render that is
killed part way (a time cap) leaves its finished files and the next render
fetches only the rest. Only https URLs on public addresses are fetched. During capture the browser may load nothing but the rendered file
and ``data:`` URLs; every other request is blocked and reported.

The renderer also measures each slide with a probe (``PROBE_JS`` from
``craft_checks.py`` when the caller passes it, else the small built-in probe
here, which only looks for text overflow) and checks that each slide of
``deck.html`` is not blank with JavaScript disabled.

The browser is the product's pinned runtime (``core/feature_map/runtime.py``:
Node, @playwright/test and the Chromium headless shell, installed on first use
into the app data folder). ``work_render_driver.mjs`` next to this file runs on
that Node and drives Chromium; this module starts it and sends it JSON-line
requests (``_Browser``). There is no other renderer and no Python Playwright.

Use it from ``work.py``. Run directly, it renders one HTML file for a quick
look: ``work_render.py --src deck.html --out DIR [--kind deck] [--size 1920x1080]``.
Exit codes: 0 rendered without failed checks, 1 a check failed, 2 usage or
environment error (for example the runtime cannot be installed or Chromium does
not start), with the reason in one line.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import http.client
import html.parser
import ipaddress
import json
import mimetypes
import os
import re
import shutil
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

MAX_DOWNLOAD = 20 * 1024 * 1024
DOWNLOAD_TIMEOUT = 20          # seconds one connect or read may wait (the socket timeout)
# Hang guards for the font cache, far above a normal fetch (a real deck linking 5 families,
# CJK included, needs 331 files: 7.8 s with the pool below). The socket timeout alone does
# not end a server that keeps sending a byte now and then, so one file also has a wall
# clock, and all the files of one stylesheet have one together.
FONT_FILE_DEADLINE_S = 120
FONT_FETCH_TOTAL_S = 600
FONT_FETCH_WORKERS = 8         # font files of one stylesheet downloaded at the same time
FONT_PROGRESS_MIN = 8          # more files than this to download: one progress line on stderr
STALE_TMP_S = 3600             # a temporary download this old belongs to a run that was killed
_READ_CHUNK = 1 << 16
NAV_TIMEOUT_MS = 60_000
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_EXTRA_TYPES = {
    ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
    ".otf": "font/otf", ".svg": "image/svg+xml", ".webp": "image/webp",
    ".avif": "image/avif", ".css": "text/css", ".js": "text/javascript",
}
# A quoted url() runs to its closing quote, so a data URI holding quotes and parentheses (an inline SVG whose
# filter is url(%23n)) is one reference; an unquoted one stops at a quote, parenthesis or space.
_CSS_URL_RE = re.compile(
    r"""url\(\s*(?P<q>["'])?(?P<u>(?(q)(?:(?!(?P=q)).)*|[^'"()\s]*))(?(q)(?P=q))\s*\)""", re.I | re.S)
_CSS_IMPORT_RE = re.compile(
    r"""@import\s+(?:url\(\s*(?P<q1>['"]?)(?P<u1>[^'")]*?)(?P=q1)\s*\)|(?P<q2>['"])(?P<u2>[^'"]*)(?P=q2))"""
    r"""(?P<rest>[^;]*);""", re.I)
_URL_ATTRS = {"src", "poster", "href", "xlink:href", "data"}
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


class RenderEnvError(Exception):
    """The machine cannot render (the pinned runtime missing, Node or Chromium does not start)."""


class FetchError(Exception):
    """A remote stylesheet or font could not be fetched or is not allowed."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path: Path) -> str:
    """Read a file as text without losing any byte (bad UTF-8 is kept as is)."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def _finding(check: str, level: str, msg: str, slide: str = "", where: str = "") -> dict:
    return {"slide": slide, "check": check, "level": level, "msg": msg, "where": where}


def _mime(path_or_url: str) -> str:
    ext = os.path.splitext(urllib.parse.urlsplit(path_or_url).path)[1].lower()
    if ext in _EXTRA_TYPES:
        return _EXTRA_TYPES[ext]
    return mimetypes.guess_type("x" + ext)[0] or "application/octet-stream"


def data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


# ── outbound fetch (font cache) ────────────────────────────────────────────

def _ip_blocked(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    ip = mapped or ip
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified):
        return True
    return ip.version == 4 and (ip in _CGNAT or ip in ipaddress.ip_network("0.0.0.0/8"))


def _resolve(host: str) -> list:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def validate_url(url: str) -> None:
    """Refuse a URL that is not https or whose host has a non-public address.

    Every address the host resolves to is checked. A DNS answer that changes
    between this check and the connection is not covered (a known limit).
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise FetchError(f"only https URLs are fetched, not {parts.scheme or 'no scheme'}: {url}")
    host = parts.hostname
    if not host or parts.username or parts.password:
        raise FetchError(f"URL has no host or carries a user name: {url}")
    try:
        ips = _resolve(host)
    except OSError as exc:
        raise FetchError(f"cannot resolve {host}: {exc}") from None
    if not ips or any(_ip_blocked(ip) for ip in ips):
        raise FetchError(f"{host} resolves to a private or local address; not fetched")


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_get(url: str) -> bytes:
    """GET an https URL after the address check, with size and time limits.

    The body must be complete: a connection that closes before ``Content-Length`` bytes
    arrived is an error (urllib's ``read`` returns the short body without one), so a cut
    off download is never kept as a whole file.
    """
    validate_url(url)
    opener = urllib.request.build_opener(_CheckedRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    deadline = time.monotonic() + FONT_FILE_DEADLINE_S
    chunks: list = []
    size = 0
    try:
        # The URL is https and its host was checked above (and on every redirect).
        with opener.open(req, timeout=DOWNLOAD_TIMEOUT) as resp:  # nosec B310
            expected = (resp.headers.get("Content-Length") or "").strip()
            while True:
                chunk = resp.read(min(_READ_CHUNK, MAX_DOWNLOAD + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                if size > MAX_DOWNLOAD:
                    raise FetchError(f"{url} is larger than {MAX_DOWNLOAD // (1024 * 1024)} MB")
                if time.monotonic() > deadline:
                    raise FetchError(f"download of {url} did not finish in {FONT_FILE_DEADLINE_S}s")
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        raise FetchError(f"download failed for {url}: {exc}") from None
    if expected.isdigit() and int(expected) != size:
        raise FetchError(f"download of {url} was cut off: {size} of {expected} bytes arrived")
    return b"".join(chunks)


def _app_data_dir() -> Path:
    """The app data dir, resolved exactly as backend config.get_app_data_dir (a skill
    script cannot import backend config): $SWARM_DATA_DIR, then ~/.swarm-ai."""
    return Path(os.environ.get("SWARM_DATA_DIR") or Path.home() / ".swarm-ai")


def font_cache_dir() -> Path:
    env = os.environ.get("POLLINATE_FONT_CACHE")
    return Path(env) if env else _app_data_dir() / "cache" / "fonts"


def _cache_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def _file_ext(url: str) -> str:
    ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
    return ext if re.fullmatch(r"\.[a-z0-9]{1,6}", ext or "") else ".bin"


def _store_path(url: str) -> Path:
    """Where one remote file is kept: ``<cache>/files/<key><ext>``, the same for every
    stylesheet and every local stylesheet that names it."""
    return font_cache_dir() / "files" / f"{_cache_key(url)}{_file_ext(url)}"


def cached_remote_file(url: str) -> Path:
    """The cached copy of one remote file (a font file); downloaded the first time.

    The file is written to a temporary name and renamed when complete, so a download that
    is cut off or killed never leaves a file under its final name, and two renders that
    fetch the same file at once both end with a complete one. Files in the cache are never
    written in place (stylesheet entries hard-link them).
    """
    path = _store_path(url)
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    data = http_get(url)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except OSError:
        Path(tmp).unlink(missing_ok=True)
        if not path.is_file():      # another render did not write it either
            raise
    return path


def _sweep_stale(root: Path) -> None:
    """Remove temporary downloads and entry folders a killed render left (older than
    STALE_TMP_S, so a render running now keeps its own)."""
    cutoff = time.time() - STALE_TMP_S
    for folder in (root, root / "files"):
        try:
            leftovers = [p for p in folder.glob(".tmp-*") if p.lstat().st_mtime < cutoff]
        except OSError:
            continue
        for p in leftovers:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)


def _fetch_files(css_url: str, urls: list) -> dict:
    """Every file of a stylesheet in the per-file store: {url: path}.

    Files already in the store are not fetched again (a render that was killed keeps what
    it finished). The others are downloaded FONT_FETCH_WORKERS at a time, each kept as soon
    as it is complete. On the first failure, or when FONT_FETCH_TOTAL_S has passed, no
    further file is started and FetchError names the file. The download threads are daemon
    threads: one still running then ends on its own (and is kept when it completes) or with
    the process, which never waits for it.
    """
    stored = {u: _store_path(u) for u in urls if _store_path(u).is_file()}
    missing = [u for u in urls if u not in stored]
    if not missing:
        return stored
    if len(missing) > FONT_PROGRESS_MIN:
        print(f"work_render: fetching {len(missing)} font files of {css_url} "
              f"({len(stored)} already in the cache)", file=sys.stderr, flush=True)
    deadline = time.monotonic() + FONT_FETCH_TOTAL_S
    todo: queue.Queue = queue.Queue()
    for u in missing:
        todo.put(u)
    done: queue.Queue = queue.Queue()
    started: list = []
    stop = threading.Event()

    def worker() -> None:
        while not stop.is_set():
            try:
                u = todo.get_nowait()
            except queue.Empty:
                return
            started.append(u)
            try:
                done.put((u, cached_remote_file(u), None))
            except Exception as exc:  # noqa: BLE001 - reported to the caller as FetchError
                done.put((u, None, exc))

    for _ in range(min(FONT_FETCH_WORKERS, len(missing))):
        threading.Thread(target=worker, name="pollinate-font", daemon=True).start()
    unfinished = set(missing)
    try:
        while unfinished:
            left = deadline - time.monotonic()
            if left <= 0:
                waiting = min((u for u in started if u in unfinished), key=missing.index,
                              default=min(unfinished, key=missing.index))
                raise FetchError(
                    f"the font files of {css_url} did not finish in {FONT_FETCH_TOTAL_S}s "
                    f"(still downloading {waiting}); {len(stored)} of {len(urls)} are in the "
                    "cache and the next render fetches only the rest")
            try:
                url, path, exc = done.get(timeout=left)
            except queue.Empty:
                continue
            unfinished.discard(url)
            if exc is None:
                stored[url] = path
                continue
            reason = str(exc) if isinstance(exc, FetchError) else f"{type(exc).__name__}: {exc}"
            raise FetchError(
                f"font file {url} of {css_url} could not be fetched: {reason}; "
                f"{len(stored)} of {len(urls)} files are in the cache and the next render "
                "fetches only the rest")
    finally:
        stop.set()
    return stored


def _link_or_copy(src: Path, dest: Path) -> None:
    try:
        os.link(src, dest)
    except OSError:                 # no hard links here (another file system, FAT, ...)
        shutil.copyfile(src, dest)


def cached_remote_css(url: str) -> Path:
    """Return the cached, local copy of a remote stylesheet; download it the first time.

    The cache entry is ``<cache>/<key>/style.css`` with every ``url()`` rewritten
    to a file next to it, plus ``source.json``. The files are downloaded concurrently
    into the per-file store (``_fetch_files``), each kept as soon as it is complete, so a
    render that is killed or fails part way leaves its finished files and the next one
    fetches only the rest. The entry is built in a temporary folder from those files and
    renamed when complete: it exists only with every file it names.
    """
    root = font_cache_dir()
    entry = root / _cache_key(url)
    css_path = entry / "style.css"
    if css_path.is_file():
        return css_path
    root.mkdir(parents=True, exist_ok=True)
    _sweep_stale(root)
    css = http_get(url).decode("utf-8", "replace")
    files: dict = {}                # absolute url -> name in the entry, in stylesheet order

    def repl(m: re.Match) -> str:
        ref = m.group("u").strip()
        if not ref or ref.startswith(("data:", "#")):
            return m.group(0)
        absolute = urllib.parse.urljoin(url, ref)
        if absolute not in files:
            files[absolute] = f"{len(files):03d}-{_cache_key(absolute)[:12]}{_file_ext(absolute)}"
        return f'url("{files[absolute]}")'

    local_css = _CSS_URL_RE.sub(repl, css)
    stored = _fetch_files(url, list(files))
    tmp = Path(tempfile.mkdtemp(prefix=".tmp-", dir=root))
    try:
        for absolute, name in files.items():
            _link_or_copy(stored[absolute], tmp / name)
        (tmp / "style.css").write_text(local_css, encoding="utf-8")
        (tmp / "source.json").write_text(
            json.dumps({"url": url, "fetched": _now(), "files": files}, indent=1), encoding="utf-8")
        try:
            os.replace(tmp, entry)
        except OSError:
            if not css_path.is_file():  # another render did not win the race either
                raise
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return css_path


# ── inlining ───────────────────────────────────────────────────────────────

def _is_remote(ref: str) -> bool:
    low = ref.lower()
    return low.startswith(("http://", "https://", "//"))


def _skip_ref(ref: str) -> bool:
    low = ref.strip().lower()
    return (not low or low.startswith(("data:", "#", "mailto:", "tel:", "javascript:", "blob:", "about:")))


def resolve_local(ref: str, base_dir: Path, root: Path):
    """Resolve a relative reference to a file inside ``root``; None when outside."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(ref).path)
    if not path or ref.lower().startswith("file:") or os.path.isabs(path):
        return None
    target = (base_dir / path).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


class Inliner:
    """Turn a source HTML file and its local files into one self-contained HTML.

    Local files are read only inside ``root``. With ``fetch=False`` nothing is
    downloaded: remote references are skipped (used to list the local files a
    source depends on).
    """

    def __init__(self, root: Path, findings: list, fetch: bool = True, points=None):
        self.root = root.resolve()
        self.findings = findings
        self.fetch = fetch
        self.used_files: set = set()
        # the page's code points (used_code_points): a @font-face whose unicode-range covers
        # none of them is left out; None keeps every face
        self.points = points

    def _local_data(self, ref: str, base_dir: Path, root: Path) -> str:
        """A local file as a data URI, or an empty value with a finding."""
        target = resolve_local(ref, base_dir, root)
        if target is None:
            self.findings.append(_finding(
                "local_file", "fail",
                f"'{ref}' points outside the work folder; copy the file into the work and link it there",
                where=ref))
            return "data:,"
        if not target.is_file():
            self.findings.append(_finding("local_file", "fail", f"file not found: {ref}", where=ref))
            return "data:,"
        if root == self.root:
            self.used_files.add(target)
        return data_uri(target.read_bytes(), _mime(target.name))

    def _remote_file_data(self, url: str) -> str:
        """A remote file named in a local stylesheet (usually a font): cache, inline."""
        if not self.fetch:
            return url
        try:
            cached = cached_remote_file(url)
        except FetchError as exc:
            self.findings.append(_finding("font_fetch", "fail", str(exc), where=url))
            return "data:,"
        return data_uri(cached.read_bytes(), _mime(url))

    def css(self, text: str, base_dir: Path, root=None, depth: int = 0) -> str:
        """Inline @import and url() of a stylesheet; files resolve inside ``root``."""
        root = root or self.root
        if depth > 6:
            self.findings.append(_finding("local_file", "fail", "@import nested too deep"))
            return text

        def imp(m: re.Match) -> str:
            ref = (m.group("u1") or m.group("u2") or "").strip()
            media = (m.group("rest") or "").strip()
            body = self.stylesheet(ref, base_dir, root, depth + 1)
            if body is None:
                return "" if self.fetch or not _is_remote(ref) else m.group(0)
            return f"@media {media} {{\n{body}\n}}" if media else body

        text = _CSS_IMPORT_RE.sub(imp, text)
        if self.points is not None:
            text = drop_unused_faces(text, self.points)
            if self.fetch:
                text = _FONT_FACE_RE.sub(lambda m: self._subset_face(m.group(0), base_dir, root), text)

        def url(m: re.Match) -> str:
            ref = m.group("u").strip()
            if _skip_ref(ref):
                return m.group(0)
            if _is_remote(ref):
                return f'url("{self._remote_file_data(_abs_url(ref))}")'
            return f'url("{self._local_data(ref, base_dir, root)}")'

        return _CSS_URL_RE.sub(url, text)

    def _subset_face(self, face: str, base_dir: Path, root: Path) -> str:
        """One @font-face with its font files inlined, each cut to the glyphs of the page's
        characters in the face's unicode-range (``subset_font``); a file that cannot be cut
        is inlined whole."""
        rng = _UNICODE_RANGE_RE.search(face)
        ranges = _ranges(rng.group(1)) if rng else []
        drawn = sorted(set(self.points) | _ALWAYS_DRAWN_POINTS)
        points = [p for p in drawn if any(lo <= p <= hi for lo, hi in ranges)] if ranges else drawn

        def url(m: re.Match) -> str:
            ref = m.group("u").strip()
            if _skip_ref(ref):
                return m.group(0)
            uri = (self._remote_file_data(_abs_url(ref)) if _is_remote(ref)
                   else self._local_data(ref, base_dir, root))
            return f'url("{_subset_uri(uri, points)}")'
        return _CSS_URL_RE.sub(url, face)

    def stylesheet(self, ref: str, base_dir: Path, root, depth: int = 0):
        """The inlined text of a linked stylesheet, or None when it cannot be read."""
        if _is_remote(ref):
            if not self.fetch:
                return None
            url = _abs_url(ref)
            try:
                css_path = cached_remote_css(url)
            except FetchError as exc:
                self.findings.append(_finding("font_fetch", "fail", str(exc), where=url))
                return None
            entry = css_path.parent.resolve()
            return self.css(read_text(css_path), entry, entry, depth)
        target = resolve_local(ref, base_dir, root)
        if target is None or not target.is_file():
            self.findings.append(_finding(
                "local_file", "fail", f"stylesheet not found inside the work: {ref}", where=ref))
            return None
        if root == self.root:
            self.used_files.add(target)
        return self.css(read_text(target), target.parent, root, depth)

    def html(self, text: str, base_dir: Path) -> str:
        scan = _TagScanner(text)
        root = self.root
        edits = []  # (start, end, replacement)
        for tag in scan.tags:
            name, attrs = tag["tag"], tag["attrs"]
            amap = {k: v for k, v in attrs}
            rel = (amap.get("rel") or "").lower().split()
            href = (amap.get("href") or "").strip()
            if name == "link" and "stylesheet" in rel and href:
                body = self.stylesheet(href, base_dir, root)
                if body is None and not self.fetch and _is_remote(href):
                    continue
                open_tag = f'<style data-pollinate-from="{html.escape(href, quote=True)}"'
                if amap.get("media"):
                    open_tag += f' media="{html.escape(amap["media"], quote=True)}"'
                edits.append((tag["start"], tag["end"], f"{open_tag}>\n{_style_safe(body or '')}\n</style>"))
                continue
            if name == "link" and _is_remote(href):
                edits.append((tag["start"], tag["end"], ""))  # preconnect, preload or icon from the web
                continue
            if name == "script" and amap.get("src"):
                src = amap["src"].strip()
                if _is_remote(src):
                    self.findings.append(_finding(
                        "remote_script", "fail",
                        f"remote script is not loaded offline: {src}; save it into the work", where=src))
                    edits.append((tag["start"], tag["element_end"], ""))
                    continue
                target = resolve_local(src, base_dir, root)
                if target is None or not target.is_file():
                    self.findings.append(_finding(
                        "local_file", "fail", f"script not found inside the work: {src}", where=src))
                    edits.append((tag["start"], tag["element_end"], ""))
                    continue
                self.used_files.add(target)
                code = read_text(target).replace("</script", "<\\/script")
                kept = [(k, v) for k, v in attrs if k != "src"]
                edits.append((tag["start"], tag["element_end"], f"{_build_tag('script', kept)}{code}</script>"))
                continue
            changed = False
            new_attrs = []
            for k, v in attrs:
                if v is not None and k in _URL_ATTRS and name not in ("a", "area", "base", "form"):
                    ref = v.strip()
                    if not (name == "link" and not rel) and not _skip_ref(ref) and not _is_remote(ref):
                        v = self._local_data(ref, base_dir, root)
                        changed = True
                elif v is not None and k == "srcset":
                    v = self._srcset(v, base_dir)
                    changed = True
                elif v is not None and k == "style" and "url(" in v.lower():
                    v = self.css(v, base_dir)
                    changed = True
                new_attrs.append((k, v))
            if changed:
                edits.append((tag["start"], tag["end"], _build_tag(name, new_attrs, tag["selfclose"])))
        for start, end in scan.style_ranges:
            edits.append((start, end, _style_safe(self.css(text[start:end], base_dir))))
        out = text
        for start, end, rep in sorted(edits, key=lambda e: e[0], reverse=True):
            out = out[:start] + rep + out[end:]
        return out

    def _srcset(self, value: str, base_dir: Path) -> str:
        parts = []
        for item in value.split(","):
            bits = item.strip().split(None, 1)
            if not bits:
                continue
            ref = bits[0]
            if not _skip_ref(ref) and not _is_remote(ref):
                ref = self._local_data(ref, base_dir, self.root)
            parts.append(" ".join([ref] + bits[1:]))
        return ", ".join(parts)


def _style_safe(css: str) -> str:
    """Text that cannot close the <style> element it is pasted into."""
    return re.sub(r"</(style)", r"<\\/\1", css, flags=re.I)


def local_files_of(src_root: Path, source: Path) -> set:
    """The local files a source uses (through CSS too), without any download."""
    inl = Inliner(src_root, [], fetch=False)
    inl.html(read_text(source), source.parent)
    return inl.used_files


def _abs_url(ref: str) -> str:
    return "https:" + ref if ref.startswith("//") else ref


def _build_tag(name: str, attrs, selfclose: bool = False) -> str:
    parts = [name]
    for k, v in attrs:
        parts.append(k if v is None else f'{k}="{html.escape(v, quote=True)}"')
    return "<" + " ".join(parts) + (" />" if selfclose else ">")


class _TagScanner(html.parser.HTMLParser):
    """Record start tags and <style> contents with their offsets in the text."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.text = text
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.tags: list = []
        self.style_ranges: list = []
        self._style_start = None
        self._script = None
        self.feed(text)
        self.close()

    def _pos(self) -> int:
        line, col = self.getpos()
        return self._line_starts[line - 1] + col

    def _start(self, tag, attrs, selfclose):
        start = self._pos()
        raw = self.get_starttag_text() or ""
        rec = {"tag": tag, "attrs": attrs, "start": start, "end": start + len(raw),
               "element_end": start + len(raw), "selfclose": selfclose}
        self.tags.append(rec)
        if tag == "style" and not selfclose:
            self._style_start = rec["end"]
        if tag == "script" and not selfclose:
            self._script = rec

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, True)

    def handle_endtag(self, tag):
        pos = self._pos()
        if tag == "style" and self._style_start is not None:
            self.style_ranges.append((self._style_start, pos))
            self._style_start = None
        if tag == "script" and self._script is not None:
            close = self.text.find(">", pos)
            self._script["element_end"] = close + 1 if close >= 0 else len(self.text)
            self._script = None


# ── slide numbers, made at render time ─────────────────────────────────────
#
# A slide's source never holds its own number: "02 / 10" written into each slide would
# change every slide when one is inserted, so the guard could prove nothing and a person's
# edit on any slide would conflict. A deck marks where the numbers go and the renderer
# writes them into the rendered copy (deck.html, so the PNGs, the PDF, the PPTX text and the
# page with JavaScript off all show them):
#
#   <span data-slide-number="2"></span> / <span data-slide-total="2"></span>
#
# ``data-slide-number`` inside a top-level <section> gets that slide's position (1-based,
# among the deck's top-level sections, in source order); ``data-slide-total`` anywhere gets
# the number of slides. The attribute's value, when it is a number from 1 to 6, is the
# least number of digits (zero padded: "2" gives 02); empty or anything else, no padding.
# The element's content is replaced, so write it empty and give it no child elements.
# ``data-slide-number`` outside every slide is left as it is.

SLIDE_NUMBER_ATTR = "data-slide-number"
SLIDE_TOTAL_ATTR = "data-slide-total"
_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                        "meta", "source", "track", "wbr"})


class _NumberScanner(html.parser.HTMLParser):
    """Top-level <section> count and the elements that carry a slide-number marker, with
    the offsets of their content: [(content start, content end, kind, pad, slide index)]."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.slides = 0
        self.marks: list = []
        self._depth = 0          # <section> nesting
        self._open: list = []    # [tag, same-tag depth, content start, kind, pad, slide]
        self.feed(text)
        self.close()

    def _pos(self) -> int:
        line, col = self.getpos()
        return self._line_starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag == "section":
            if self._depth == 0:
                self.slides += 1
            self._depth += 1
        for o in self._open:
            if o[0] == tag:
                o[1] += 1
        if self._open or tag in _VOID_TAGS:
            return
        amap = dict(attrs)
        kind = ("number" if SLIDE_NUMBER_ATTR in amap else
                "total" if SLIDE_TOTAL_ATTR in amap else None)
        if kind is None or (kind == "number" and self._depth == 0):
            return
        value = (amap.get(SLIDE_NUMBER_ATTR if kind == "number" else SLIDE_TOTAL_ATTR) or "").strip()
        pad = int(value) if value.isdigit() and 1 <= int(value) <= 6 else 0
        start = self._pos() + len(self.get_starttag_text() or "")
        self._open.append([tag, 1, start, kind, pad, self.slides])

    def handle_startendtag(self, tag, attrs):
        """``<x/>`` has no content to fill, and a self-closed section holds no slide."""

    def handle_endtag(self, tag):
        if self._open and self._open[-1][0] == tag:
            o = self._open[-1]
            o[1] -= 1
            if o[1] == 0:
                self._open.pop()
                self.marks.append((o[2], self._pos(), o[3], o[4], o[5]))
        if tag == "section" and self._depth:
            self._depth -= 1


def number_slides(text: str) -> str:
    """``text`` (a deck's HTML) with every slide-number marker filled in (above)."""
    if SLIDE_NUMBER_ATTR not in text and SLIDE_TOTAL_ATTR not in text:
        return text
    scan = _NumberScanner(text)
    out = text
    for start, end, kind, pad, slide in sorted(scan.marks, reverse=True):
        if end < start:
            continue
        n = slide if kind == "number" else scan.slides
        out = out[:start] + str(n).zfill(pad) + out[end:]
    return out


# ── font faces a page uses ─────────────────────────────────────────────────
#
# A web-font stylesheet splits a large (CJK) family into many faces, each with the
# ``unicode-range`` it covers; inlining all of them put every subset of every weight into
# deck.html (a 12-slide Chinese deck: tens of MB). A face whose range covers no character
# of the page is never used to draw, so it is left out. A face without a range is kept.

_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^{}]*\}", re.I)
_UNICODE_RANGE_RE = re.compile(r"unicode-range\s*:\s*([^;}]*)", re.I)
_RANGE_TOKEN_RE = re.compile(r"U\+([0-9A-Fa-f?]{1,6})(?:-([0-9A-Fa-f]{1,6}))?", re.I)
_TEXT_SUFFIXES = (".css", ".js", ".mjs", ".html", ".htm", ".svg", ".json", ".txt", ".md")


def _ranges(value: str) -> list:
    out = []
    for m in _RANGE_TOKEN_RE.finditer(value):
        lo = m.group(1)
        if "?" in lo:
            out.append((int(lo.replace("?", "0"), 16), int(lo.replace("?", "F"), 16)))
        else:
            out.append((int(lo, 16), int(m.group(2), 16) if m.group(2) else int(lo, 16)))
    return out


def _covers(ranges: list, points: list) -> bool:
    import bisect
    for lo, hi in ranges:
        i = bisect.bisect_left(points, lo)
        if i < len(points) and points[i] <= hi:
            return True
    return False


def drop_unused_faces(css: str, points: list) -> str:
    """``css`` without the @font-face rules whose unicode-range covers none of ``points``
    (sorted code points)."""
    def keep(m: re.Match) -> str:
        rng = _UNICODE_RANGE_RE.search(m.group(0))
        if not rng:
            return m.group(0)
        ranges = _ranges(rng.group(1))
        return m.group(0) if not ranges or _covers(ranges, points) else ""
    return _FONT_FACE_RE.sub(keep, css)


_CSS_ESCAPE_RE = re.compile(r"\\([0-9A-Fa-f]{1,6})")
_JS_ESCAPE_RE = re.compile(r"\\u(?:\{([0-9A-Fa-f]{1,6})\}|([0-9A-Fa-f]{4}))")
# a character above U+FFFF written as a UTF-16 pair (minified JS, JSON with ASCII output)
_JS_PAIR_RE = re.compile(r"\\u(d[89ab][0-9a-f]{2})\\u(d[c-f][0-9a-f]{2})", re.I)


def _escaped_chars(text: str) -> set:
    """The characters a text writes as escapes: HTML character references (``&#x4E2D;``,
    ``&mdash;``), CSS escapes (``\\2192``) and JavaScript escapes (``\\u4e2d``,
    ``\\u{1F600}``)."""
    chars = set(html.unescape(text)) if "&" in text else set()
    codes = [m.group(1) for m in _CSS_ESCAPE_RE.finditer(text)]
    codes += [m.group(1) or m.group(2) for m in _JS_ESCAPE_RE.finditer(text)]
    for hexd in codes:
        cp = int(hexd, 16)
        if 0 < cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF:
            chars.add(chr(cp))
    for m in _JS_PAIR_RE.finditer(text):
        hi, lo = int(m.group(1), 16), int(m.group(2), 16)
        chars.add(chr(0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00)))
    return chars


# Characters the browser may draw that the page's text does not hold: printable ASCII and
# the punctuation, list markers, arrows and symbols CSS adds (list-style bullets,
# text-overflow's ellipsis, quotes, automatic hyphens, counters). A face the page keeps
# keeps these glyphs too (Inliner._subset_face): with glyph subsetting a missing one would
# fall back to another font and change the picture. They do not keep a face by themselves.
_ALWAYS_DRAWN = (set(map(chr, range(0x20, 0x7F))) | set("\u00a0\u00ad\u00b7\u00d7")
                 | set(map(chr, range(0x2010, 0x2028))) | set("\u2030\u2032\u2033\u2039\u203a\u20ac\u2122")
                 | set("\u2190\u2191\u2192\u2193\u2212\u25aa\u25ab\u25cf\u25cb\u25e6\u25a0\u25a1\u2713\ufffd"))


def used_code_points(src_root: Path, source: Path, text: str) -> list:
    """The sorted code points the page may draw: the characters of its source and of the
    local text files it uses (stylesheets, scripts, SVG), with the characters they write as
    escapes, each in upper and lower case (``text-transform``), and the digits and
    separators the renderer writes (slide numbers)."""
    chars = set(text) | _escaped_chars(text) | set("0123456789 /")
    for p in local_files_of(src_root, source):
        if p.suffix.lower() in _TEXT_SUFFIXES:
            try:
                body = read_text(p)
            except OSError:
                continue
            chars |= set(body) | _escaped_chars(body)
    cased = set()
    for c in chars:
        cased.update(c.upper(), c.lower(), c.title(), c.casefold())
    return sorted(ord(c) for c in chars | cased)


_ALWAYS_DRAWN_POINTS = frozenset(map(ord, _ALWAYS_DRAWN))


# ── glyph subsets of the inlined fonts ─────────────────────────────────────
#
# A web-font face (one unicode-range slice of a CJK family, say) holds every glyph of its
# range; a deck draws a few of them. Each inlined font file is cut to the glyphs of the
# page's characters in its range with fontTools (MIT, bundled with the backend; brotli
# reads and writes woff2), keeping its format, its layout features, names, hinting and
# variations, so the page draws the same pixels. The cut is cached in the font cache
# (``subsets/``), keyed by the font's bytes and the characters kept, so the next render
# of the same deck pays nothing. Without fontTools (or brotli, for a woff2 file), or for a
# file it cannot read, the face is inlined whole, as before.

SUBSET_DIR = "subsets"
# Tables the subsetter drops by default that can draw: embedded bitmaps.
_KEEP_TABLES = {"EBDT", "EBLC", "EBSC"}
# Part of every cache key: change it when the options in subset_font change, so a cut made
# with other options is never served again (fontTools' own version is in the key too).
SUBSET_OPTIONS_VERSION = "1"
# A WOFF or WOFF2 file says how large the font is once unpacked (totalSfntSize); one that
# says more than this is inlined whole, never unpacked here. The largest CJK families are
# about 30 MB unpacked; a web font slice is well under 1 MB.
SUBSET_MAX_SFNT = 64 * 1024 * 1024
# Cost, measured on a 12-slide Chinese deck (Noto Sans SC and Noto Serif SC in four weights,
# Inter, Space Grotesk: 134 faces, 34 distinct files): the render took 6.1 s before
# subsetting, 10.9 s with an empty subset cache and 5.7 s with a warm one.


def _subset_uri(uri: str, points: list) -> str:
    """A ``data:`` URI of a font, cut to ``points``; the URI as it is when it cannot be."""
    head, sep, b64 = uri.partition(";base64,")
    if not sep or not head.startswith("data:") or not points:
        return uri
    try:
        data = base64.b64decode(b64, validate=True)
    except ValueError:
        return uri
    cut = subset_font(data, points)
    return data_uri(cut, head[5:]) if cut is not None else uri


def subset_font(data: bytes, points: list):
    """``data`` (a TrueType, OpenType, WOFF or WOFF2 font) with only the glyphs ``points``
    need, in the same format; None when fontTools is missing, cannot read the font, the
    font says it unpacks to more than SUBSET_MAX_SFNT, maps none of ``points``, or the cut
    is not smaller. fontTools also stops unpacking at the size the file declares."""
    try:
        import logging
        import fontTools
        from fontTools import subset
        from fontTools.ttLib import TTFont
    except ImportError:
        return None
    if data[:4] in (b"wOFF", b"wOF2") and (
            len(data) < 20 or int.from_bytes(data[16:20], "big") > SUBSET_MAX_SFNT):
        return None   # says it unpacks to more than any real font: never unpacked
    key = hashlib.sha256(data).hexdigest()[:32] + "-" + hashlib.sha256(
        f"{SUBSET_OPTIONS_VERSION}|{fontTools.version}|{','.join(map(str, points))}".encode("ascii")
    ).hexdigest()[:16]
    cache = font_cache_dir() / SUBSET_DIR / key
    try:
        return cache.read_bytes()
    except OSError:
        pass
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    try:
        font = TTFont(BytesIO(data))
        flavor = font.flavor
        cmap = font.getBestCmap() or {}
        if not any(p in cmap for p in points):
            return None   # nothing of the page in it: a font with no glyph left may not load
        opts = subset.Options()
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.name_languages = ["*"]
        opts.name_legacy = True
        opts.legacy_kern = True
        opts.notdef_outline = True
        opts.drop_tables = [t for t in opts.drop_tables if t not in _KEEP_TABLES]
        cutter = subset.Subsetter(opts)
        cutter.populate(unicodes=points)
        cutter.subset(font)
        font.flavor = flavor
        out = BytesIO()
        font.save(out)
        cut = out.getvalue()
    except Exception:  # noqa: BLE001 - any font fontTools cannot cut is inlined whole
        return None
    if len(cut) >= len(data):
        return None
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f".{cache.name}.{os.getpid()}.tmp")
        tmp.write_bytes(cut)
        os.replace(tmp, cache)
    except OSError:
        pass  # a cache that cannot be written only costs the next render the time
    return cut


# ── capture ────────────────────────────────────────────────────────────────

BUILTIN_PROBE_JS = r"""
(slideId) => {
  const root = document.querySelector('[data-slide-id="' + CSS.escape(slideId) + '"]') || document.body;
  const r0 = root.getBoundingClientRect();
  const rel = (r) => [Math.round(r.left - r0.left), Math.round(r.top - r0.top),
                      Math.round(r.width), Math.round(r.height)];
  const roleOf = (el) => {
    if (el.dataset && el.dataset.role) return el.dataset.role;
    const tag = el.tagName.toLowerCase();
    const cls = (el.className && el.className.toString()) || '';
    if (tag === 'h1' || tag === 'h2' || /\btitle\b/.test(cls)) return 'title';
    if (/^h[3-6]$/.test(tag) || /\bsubtitle\b/.test(cls)) return 'subtitle';
    if (tag === 'figcaption' || /\bcaption\b/.test(cls)) return 'caption';
    if (tag === 'label' || /\blabel\b/.test(cls)) return 'label';
    return 'body';
  };
  const texts = [];
  for (const el of root.querySelectorAll('*')) {
    const own = Array.from(el.childNodes).filter(n => n.nodeType === 3 && n.textContent.trim());
    if (!own.length) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const range = document.createRange();
    range.selectNodeContents(el);
    const rects = Array.from(range.getClientRects()).filter(r => r.width > 0 && r.height > 0);
    if (!rects.length) continue;
    const tops = new Set(rects.map(r => Math.round(r.top)));
    const tb = range.getBoundingClientRect();
    const text = own.map(n => n.textContent).join(' ').replace(/\s+/g, ' ').trim();
    texts.push({
      text: text.slice(0, 200), role: roleOf(el), font_px: parseFloat(cs.fontSize),
      lines: tops.size, nowrap: cs.whiteSpace.indexOf('nowrap') >= 0 || el.hasAttribute('data-nowrap'),
      box: rel(tb), container: rel(el.getBoundingClientRect()), chars: text.length,
    });
  }
  const images = Array.from(root.querySelectorAll('img')).map(img => ({
    src: (img.getAttribute('src') || '').slice(0, 80), box: rel(img.getBoundingClientRect()),
    loaded: img.complete && img.naturalWidth > 0,
  }));
  return {slide: slideId, w: Math.round(r0.width), h: Math.round(r0.height),
          texts: texts, blocks: [], images: images};
}
"""

# deck.html opened with JavaScript off (a shared file in a mail or chat preview): a deck
# runtime's entrance effects keep content at opacity 0 until a script marks the slide
# active (the shipped <deck-stage> designs key ``.reveal`` on ``data-deck-active``), so the
# slide shows empty. Only without JavaScript, everything a slide holds is made visible;
# with JavaScript on this changes nothing, so the presented deck keeps its effects.
_NOSCRIPT_CSS = ("<noscript><style>section, section *"
                 "{opacity:1!important;visibility:visible!important}</style></noscript>")

_MARK_SLIDES_JS = r"""
() => {
  const all = Array.from(document.querySelectorAll('section')).filter(
    s => !(s.parentElement && s.parentElement.closest('section')));
  let n = 0;
  return all.map((s, i) => {
    s.setAttribute('data-pollinate-index', String(i));
    if (!s.getAttribute('data-slide-id')) s.setAttribute('data-slide-id', 'new-' + (++n));
    return s.getAttribute('data-slide-id');
  });
}
"""

_SETTLE_JS = r"""
async () => {
  await Promise.all(Array.from(document.fonts).map(f => f.load().catch(() => null)));
  await document.fonts.ready;
  await Promise.all(Array.from(document.images).map(i => i.decode ? i.decode().catch(() => null) : null));
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  return Array.from(document.fonts).filter(f => f.status === 'error').map(f => f.family);
}
"""


def builtin_evaluate(measure: dict, canvas: dict) -> list:
    """The fallback check when craft_checks.py is not installed: text overflow only."""
    out = []
    w, h = canvas.get("w") or measure.get("w"), canvas.get("h") or measure.get("h")
    for t in measure.get("texts", []):
        x, y, bw, bh = t["box"]
        cx, cy, cw, ch = t["container"]
        if x < -1 or y < -1 or x + bw > w + 1 or y + bh > h + 1:
            out.append(_finding("overflow", "fail", "text goes outside the slide", measure["slide"], t["text"][:60]))
        elif x < cx - 1 or y < cy - 1 or x + bw > cx + cw + 1 or y + bh > cy + ch + 1:
            out.append(_finding("overflow", "fail", "text overflows its box", measure["slide"], t["text"][:60]))
    return out


def _is_blank(png: bytes) -> bool:
    from PIL import Image  # Pillow ships with the SwarmAI backend
    img = Image.open(BytesIO(png)).convert("L")
    lo, hi = img.getextrema()
    return hi - lo < 8


def _pdf_pages(path: Path) -> int:
    try:
        from pypdf import PdfReader
        return len(PdfReader(str(path)).pages)
    except ImportError:
        return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", path.read_bytes()))


def _print_css(w: int, h: int) -> str:
    top = "section:not(section section)"
    return (
        '<style data-pollinate="print">'
        f"@page{{size:{w}px {h}px;margin:0}}"
        "@media print{html,body{margin:0!important;padding:0!important}"
        f"body>*:not(section):not(:has({top})){{display:none!important}}"
        f"{top}{{width:{w}px!important;height:{h}px!important;overflow:hidden!important;"
        "break-after:page;break-inside:avoid;margin:0!important;box-sizing:border-box}"
        f"{top}:last-of-type{{break-after:auto}}}}"
        "</style>")


_CAPTURE_CSS = (
    "body[data-pollinate-capture] section:not(section section):not([data-pollinate-current])"
    "{display:none!important}"
    # A deck runtime may hide inactive slides with visibility/opacity instead of display
    # (the shipped <deck-stage> does: visibility:hidden + opacity:0). The slide being
    # captured is shown whatever its runtime thinks the active slide is.
    "body[data-pollinate-capture] [data-pollinate-current]"
    "{visibility:visible!important;opacity:1!important}")

# Mark the slide being captured. Besides our own attribute it gets ``data-deck-active``, the
# active-slide attribute of the shipped <deck-stage> runtime, which design-system CSS keys
# entrance effects on (``section[data-deck-active] .reveal``); and every <deck-stage> gets
# ``noscale``, its documented switch to render at the authored size for capture.
# Take the slide-number markers of the captured slide out of the layout and say whether it
# has any: a second screenshot then is the slide's "look" without its generated numbers,
# which an insert elsewhere changes (cut compares looks across versions). display:none, not
# visibility: a hidden "10" is wider than a hidden "9" and would move the text beside it;
# with the markers gone, every version lays the rest out the same way.
_HIDE_NUMBERS_JS = (
    "(sel) => { const s = document.querySelector(sel); if (!s) { return 0; }"
    " const m = s.querySelectorAll('[data-slide-number], [data-slide-total]');"
    " m.forEach(e => { e.setAttribute('data-pollinate-display', e.style.display || '');"
    " e.style.setProperty('display', 'none', 'important'); }); return m.length; }")
_SHOW_NUMBERS_JS = (
    "(sel) => { const s = document.querySelector(sel); if (!s) { return; }"
    " s.querySelectorAll('[data-pollinate-display]').forEach(e => {"
    " const v = e.getAttribute('data-pollinate-display'); e.removeAttribute('data-pollinate-display');"
    " if (v) { e.style.display = v; } else { e.style.removeProperty('display'); } }); }")

_MARK_CURRENT_JS = (
    "(i) => { document.querySelectorAll('deck-stage').forEach(d => d.setAttribute('noscale', ''));"
    " document.querySelectorAll('[data-pollinate-index]').forEach(s => {"
    " const on = s.getAttribute('data-pollinate-index') === String(i);"
    " s.toggleAttribute('data-pollinate-current', on); s.toggleAttribute('data-deck-active', on); }); }")


# ── text layer (the editable PPTX export) ──────────────────────────────────
#
# TEXT_LAYER_JS measures every visible text block of one slide as the browser laid it out
# and then hides exactly that text, so the next screenshot is the slide without it: the
# background picture of an editable PPTX slide (export_pptx.py puts the text back as text
# boxes). TEXT_LAYER_RESTORE_JS undoes the hiding. Both run through the driver's "eval".
#
# A block is the text a block container (the nearest ancestor whose display is not inline)
# holds directly: its text nodes and <br>s, in order, with nested blocks being blocks of
# their own. Per block: its box in slide pixels (unrotated; ``rot`` in degrees clockwise),
# the lines as laid out, alignment, line height, a first-line indent, and its runs (text
# with one computed style each: font family list, size, weight, style, colour, letter
# spacing, underline, strike, caps, baseline shift, shadow).
#
# The text is hidden with a CSS custom highlight over exactly those text nodes, which paints
# their fill and decorations transparent (``text-shadow: none`` goes on their owner
# elements, because a highlight does not remove the originating shadow). Paint only: layout
# cannot move, and unlike ``visibility: hidden`` the element's own background, border, list
# marker and pseudo-element content stay in the picture.
#
# A block a text box cannot reproduce stays visible in the picture and is listed under
# ``kept_as_picture`` with the reason: transparent or gradient-clipped fill, a skewed,
# mirrored or 3D transform, vertical writing, text cut off by its box, SVG or form text.
TEXT_LAYER_JS = r"""
(slideId) => {
  const NAME = 'pollinate-text-layer';
  const root = document.querySelector('[data-slide-id="' + CSS.escape(slideId) + '"]');
  if (!root) return null;
  const r0 = root.getBoundingClientRect();
  const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) ? n : 0; };
  const round2 = (v) => Math.round(v * 100) / 100;

  // Any CSS colour (oklch, color(), named, ...) to sRGB bytes + alpha, through a canvas pixel.
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  const colours = new Map();
  const rgba = (css) => {
    if (colours.has(css)) return colours.get(css);
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = '#000';
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    const out = [d[0], d[1], d[2], round2(d[3] / 255)];
    colours.set(css, out);
    return out;
  };

  // The 2x2 linear part of an element's own transform (translate does not change it);
  // null when it is not a 2D transform.
  const ANGLE = /^-?[\d.]+(deg|rad|turn|grad)$/;
  const ownLinear = (cs) => {
    let m = new DOMMatrix();
    if (cs.rotate && cs.rotate !== 'none') {
      if (!ANGLE.test(cs.rotate.trim())) return null;
      m = m.multiply(new DOMMatrix('rotate(' + cs.rotate + ')'));
    }
    if (cs.scale && cs.scale !== 'none') {
      const s = cs.scale.trim().split(/\s+/).map(parseFloat);
      if (s.length > 2 || s.some(v => !Number.isFinite(v))) return null;
      m = m.multiply(new DOMMatrix('scale(' + s[0] + ',' + (s.length > 1 ? s[1] : s[0]) + ')'));
    }
    if (cs.transform && cs.transform !== 'none') {
      const t = new DOMMatrix(cs.transform);
      if (!t.is2D) return null;
      m = m.multiply(t);
    }
    return m;
  };
  // The accumulated transform from el up to the slide (the slide's own is not counted).
  const chainOf = (el) => {
    let total = new DOMMatrix();
    const moved = [];
    for (let e = el; e && e !== root; e = e.parentElement) {
      const m = ownLinear(getComputedStyle(e));
      if (m === null) return null;
      if (!m.isIdentity) moved.push(e);
      total = m.multiply(total);
    }
    return { m: total, moved };
  };
  // Transforms off for measuring the layout frame. Transitions go off first (a transition
  // wins over !important, so the box would be read mid-way), and come back only after the
  // transforms are back and the style is computed, so nothing animates. Each element's
  // style attribute is put back exactly as it was (longhands included).
  const TRANSFORMS = ['transform', 'rotate', 'scale', 'translate'];
  const untransform = (els) => {
    const saved = els.map(e => [e, e.getAttribute('style')]);
    const put = (e, v) => { if (v === null) e.removeAttribute('style'); else e.setAttribute('style', v); };
    for (const e of els) e.style.setProperty('transition', 'none', 'important');
    for (const e of els) getComputedStyle(e).transition;
    for (const e of els) for (const p of TRANSFORMS) e.style.setProperty(p, 'none', 'important');
    return () => {
      for (const [e, v] of saved) { put(e, v); e.style.setProperty('transition', 'none', 'important'); }
      for (const e of els) getComputedStyle(e).transform;
      for (const [e, v] of saved) put(e, v);
    };
  };

  const inlineDisplay = (d) => d === 'inline' || d === 'contents' || d.startsWith('ruby');
  const blockOf = (node) => {
    let el = node.parentElement;
    while (el && el !== root && inlineDisplay(getComputedStyle(el).display)) el = el.parentElement;
    return el || root;
  };
  const opacityOf = (el) => {
    let o = 1;
    for (let e = el; e; e = e.parentElement) {
      o *= num(getComputedStyle(e).opacity);
      if (e === root) break;
    }
    return o;
  };
  const clippedText = (el) => {
    for (let e = el; e && e !== root; e = e.parentElement) {
      if (getComputedStyle(e).backgroundClip === 'text' ||
          getComputedStyle(e).webkitBackgroundClip === 'text') return true;
    }
    return false;
  };
  const decorationOf = (el, block) => {
    const lines = new Set();
    for (let e = el; e; e = e.parentElement) {
      for (const l of (getComputedStyle(e).textDecorationLine || '').split(/\s+/)) lines.add(l);
      if (e === block || e === root) break;
    }
    return { underline: lines.has('underline'), strike: lines.has('line-through') };
  };
  const shadowOf = (cs) => {
    const t = cs.textShadow;
    if (!t || t === 'none') return null;
    const first = t.split(/,(?![^(]*\))/)[0];
    const colour = (first.match(/(rgba?|oklch|oklab|lab|lch|color|hsla?)\([^)]*\)|#[0-9a-f]+/i) || ['rgb(0,0,0)'])[0];
    const lens = first.replace(colour, '').trim().split(/\s+/).map(num);
    return { color: rgba(colour), x: lens[0] || 0, y: lens[1] || 0, blur: lens[2] || 0 };
  };
  // True when an ancestor that clips its overflow (a card with overflow:hidden) cuts the
  // text: a text box would show the part the page hides. ``flat``: no transform between the
  // block and the slide, so the rectangles are in the frame the CSS line-height is in.
  const clippedByAncestor = (block, parts, flat) => {
    let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
    for (const p of parts) {
      const range = document.createRange();
      range.selectNodeContents(p.node);
      // vertically the line boxes count (what the page lays out), not the font's taller
      // content area: a heading at line-height 1 in a wrapper of its own height is not cut
      // (ink a glyph draws beyond its line box, a descender, is not looked at). Rotated or
      // scaled text keeps its whole rectangle: those are not in the line-height's frame.
      const lh = !flat || p.cs.lineHeight === 'normal' ? 0 : num(p.cs.lineHeight);
      for (const q of range.getClientRects()) {
        if (q.width <= 0 && q.height <= 0) continue;
        const inset = lh && q.height > lh ? (q.height - lh) / 2 : 0;
        l = Math.min(l, q.left); t = Math.min(t, q.top + inset);
        r = Math.max(r, q.right); b = Math.max(b, q.bottom - inset);
      }
    }
    if (!(r > l)) return false;
    for (let e = block.parentElement; e && e !== root; e = e.parentElement) {
      const cs = getComputedStyle(e);
      const cx = cs.overflowX !== 'visible', cy = cs.overflowY !== 'visible';
      if (!cx && !cy) continue;
      const er = e.getBoundingClientRect();
      const x0 = er.left + e.clientLeft, y0 = er.top + e.clientTop;
      if (cx && (l < x0 - 1 || r > x0 + e.clientWidth + 1)) return true;
      if (cy && (t < y0 - 1 || b > y0 + e.clientHeight + 1)) return true;
    }
    return false;
  };
  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEMPLATE', 'NOSCRIPT', 'TEXTAREA', 'SELECT', 'OPTION',
                        'BUTTON', 'IFRAME', 'OBJECT', 'CANVAS', 'VIDEO', 'AUDIO']);

  // 1. Walk the slide: text nodes and <br>s, grouped by block in document order.
  const blocks = new Map();
  const kept = [];
  const keptText = (el) => (el.textContent || '').replace(/\s+/g, ' ').trim();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode(n) {
      if (n.nodeType === 1) {
        if (n.namespaceURI === 'http://www.w3.org/2000/svg' || SKIP.has(n.tagName)) {
          const cs = getComputedStyle(n);
          const t = keptText(n);
          if (t && cs.display !== 'none' && n.tagName !== 'SCRIPT' && n.tagName !== 'STYLE'
              && n.tagName !== 'TEMPLATE' && n.tagName !== 'NOSCRIPT') {
            kept.push({ text: t.slice(0, 200), reason: n.namespaceURI === 'http://www.w3.org/2000/svg'
              ? 'SVG text' : 'text inside a form control or embedded object' });
          }
          return NodeFilter.FILTER_REJECT;
        }
        return getComputedStyle(n).display === 'none' ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
      }
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  // In a flex or grid container each run of text between two child elements is its own
  // (anonymous) item, placed on its own: each is a block of its own.
  const segmentOf = (n, block) => {
    if (n.parentElement !== block || !/flex|grid/.test(getComputedStyle(block).display)) return 0;
    let k = 0;
    for (let s = n.previousSibling; s; s = s.previousSibling) if (s.nodeType === 1) k++;
    return k;
  };
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === 1 && n.tagName !== 'BR') continue;
    const block = blockOf(n);
    if (!blocks.has(block)) blocks.set(block, new Map());
    const segs = blocks.get(block);
    const seg = segmentOf(n, block);
    if (!segs.has(seg)) segs.set(seg, []);
    segs.get(seg).push(n);
  }

  // 2. Measure each block.
  const out = [];
  const hideNodes = [];
  const ownersWithShadow = new Set();
  const groups = [];
  for (const [block, segs] of blocks) for (const items of segs.values()) groups.push([block, items]);
  for (const [block, items] of groups) {
    const bcs = getComputedStyle(block);
    const parts = [];          // {node, cs, text, style} or {br: true}
    let reason = null;
    for (const n of items) {
      if (n.nodeType === 1) { parts.push({ br: true }); continue; }
      const owner = n.parentElement;
      const cs = getComputedStyle(owner);
      if (cs.visibility !== 'visible') continue;
      const opacity = opacityOf(owner);
      if (opacity < 0.01) continue;
      const solid = n.data.trim() !== '';
      if (solid) {
        const range = document.createRange();
        range.selectNodeContents(n);
        if (!Array.from(range.getClientRects()).some(r => r.width > 0 && r.height > 0)) continue;
        const fill = rgba(cs.webkitTextFillColor || cs.color);
        if (fill[3] === 0 || clippedText(owner)) reason = reason || 'transparent or gradient text fill';
        if ((cs.writingMode || 'horizontal-tb') !== 'horizontal-tb') reason = reason || 'vertical writing mode';
      }
      parts.push({ node: n, cs, opacity, solid });
    }
    const solidParts = parts.filter(p => p.solid);
    if (!solidParts.length) continue;
    const blockText = () => solidParts.map(p => p.node.data).join(' ').replace(/\s+/g, ' ').trim().slice(0, 200);
    const chain = chainOf(block);
    let scale = 1, angle = 0;
    if (chain === null) {
      reason = reason || 'a skewed, mirrored or 3D transform';
    } else {
      const [a, b, c, d] = [chain.m.a, chain.m.b, chain.m.c, chain.m.d];
      scale = Math.hypot(a, b);
      angle = Math.atan2(b, a) * 180 / Math.PI;
      if (scale < 1e-6 || Math.abs(c + b) > 1e-3 * scale || Math.abs(d - a) > 1e-3 * scale) {
        reason = reason || 'a skewed, mirrored or 3D transform';
      }
    }
    if (!reason) {
      const ox = bcs.overflowX, oy = bcs.overflowY;
      const clips = (ox !== 'visible' || oy !== 'visible' || bcs.textOverflow === 'ellipsis'
                     || (bcs.webkitLineClamp && bcs.webkitLineClamp !== 'none'));
      if (clips && (block.scrollWidth > block.clientWidth + 1 || block.scrollHeight > block.clientHeight + 1)) {
        reason = 'text cut off by its box';
      }
    }
    if (!reason && clippedByAncestor(block, solidParts, !chain.moved.length)) {
      reason = 'text cut off by its box';
    }
    if (reason) { kept.push({ text: blockText(), reason }); continue; }

    const before = block.getBoundingClientRect();
    const restore = chain.moved.length ? untransform(chain.moved) : null;
    let geos;
    try {
      geos = measureGroup(block, bcs, parts);
    } finally {
      if (restore) restore();
    }
    if (geos.kept) { kept.push({ text: blockText(), reason: geos.kept }); continue; }
    if (!geos.length) continue;
    for (const geo of geos) {
      let [x, y, w, h] = geo.box;
      if (restore) {
        // place the unrotated box around the transformed centre of the same point
        const ub = geo.borderBox;
        const dx = x + w / 2 - (ub[0] + ub[2] / 2), dy = y + h / 2 - (ub[1] + ub[3] / 2);
        const m = chain.m;
        const cx = before.left - r0.left + before.width / 2 + m.a * dx + m.c * dy;
        const cy = before.top - r0.top + before.height / 2 + m.b * dx + m.d * dy;
        w *= scale; h *= scale;
        x = cx - w / 2; y = cy - h / 2;
      }
      const runs = geo.runs.map(r => Object.assign(r, {
        font_px: round2(r.font_px * scale), letter_spacing_px: round2(r.letter_spacing_px * scale),
      }));
      out.push({
        text: runs.map(r => r.text).join(''),
        box: [round2(x), round2(y), round2(w), round2(h)],
        rot: round2(((angle % 360) + 360) % 360),
        align: geo.align, rtl: bcs.direction === 'rtl', wrap: geo.wrap,
        line_height_px: round2(geo.lineHeight * scale), line_height_normal: geo.lineHeightNormal,
        indent_px: round2(geo.indent * scale),
        lines: geo.lines.map(l => ({ text: l.text, box: [round2(l.x * scale), round2(l.y * scale),
                                                         round2(l.w * scale), round2(l.h * scale)] })),
        runs,
      });
    }
    for (const p of parts) {
      if (!p.node) continue;
      hideNodes.push(p.node);
      if (p.cs.textShadow && p.cs.textShadow !== 'none') ownersWithShadow.add(p.node.parentElement);
    }
  }

  // A block's text as one box, or as one box per piece when something that is not text (an
  // inline picture, a pill, a padded inline box) sits between two pieces of one line: one
  // text box would draw them packed together. Several lines around such a gap stay a
  // picture: their wrap cannot be rebuilt from boxes.
  function measureGroup(block, bcs, parts) {
    const geo = measureBlock(block, bcs, parts, false);
    if (!geo) return [];
    if (!geo.gaps.length) return [geo];
    if (geo.lines.length > 1) return { kept: 'text flows around an inline box or picture' };
    const out = [];
    let start = 0;
    for (const cut of geo.gaps.concat([parts.length])) {
      const piece = measureBlock(block, bcs, parts.slice(start, cut), true);
      if (piece) out.push(piece);
      start = cut;
    }
    return out;
  }

  // Measure one block in its current (untransformed) frame, relative to the slide. ``tight``:
  // the box is the text's own extent (an anonymous flex item, or a piece of a line).
  function measureBlock(block, bcs, parts, tight) {
    const rect = block.getBoundingClientRect();
    const ws = bcs.whiteSpace || 'normal';
    const runs = [];
    let text = '';
    const keyOf = (s) => JSON.stringify([s.family, s.font_px, s.weight, s.italic, s.color,
      s.letter_spacing_px, s.underline, s.strike, s.caps, s.baseline, s.shadow]);
    const push = (piece, style) => {
      if (!piece) return;
      const last = runs[runs.length - 1];
      if (last && last.key === keyOf(style)) last.text += piece;
      else runs.push(Object.assign({ text: piece, key: keyOf(style) }, style));
      text += piece;
    };
    let lastStyle = null;
    for (const p of parts) {
      if (p.br) {
        // a space before a forced break is not shown
        if (runs.length) { const l = runs[runs.length - 1]; l.text = l.text.replace(/ +$/, ''); text = text.replace(/ +$/, ''); }
        if (lastStyle) push('\n', lastStyle);
        continue;
      }
      const cs = p.cs;
      const pws = cs.whiteSpace || ws;
      // control characters draw nothing, and PowerPoint text cannot hold them
      let t = p.node.data.replace(/[\u0000-\u0008\u000b\u000e-\u001f\u007f]/g, '');
      const keep = pws === 'pre' || pws === 'pre-wrap' || pws === 'break-spaces';
      if (keep) t = t.replace(/\r\n?/g, '\n');
      else if (pws === 'pre-line') t = t.replace(/[ \t\f\r]+/g, ' ').replace(/ ?\n ?/g, '\n');
      else t = t.replace(/[ \t\n\r\f]+/g, ' ');
      if (!keep && t.startsWith(' ') && (text === '' || /[ \n]$/.test(text))) t = t.slice(1);
      const tt = cs.textTransform;
      if (tt === 'lowercase') t = t.toLowerCase();
      else if (tt === 'capitalize') t = t.replace(/(^|[\s\-])(\S)/g, (m, a, b) => a + b.toUpperCase());
      const fill = rgba(cs.webkitTextFillColor || cs.color);
      const deco = decorationOf(p.node.parentElement, block);
      const va = cs.verticalAlign;
      const style = {
        family: cs.fontFamily, font_px: num(cs.fontSize), weight: parseInt(cs.fontWeight, 10) || 400,
        italic: cs.fontStyle !== 'normal',
        color: [fill[0], fill[1], fill[2], round2(fill[3] * p.opacity)],
        letter_spacing_px: cs.letterSpacing === 'normal' ? 0 : num(cs.letterSpacing),
        underline: deco.underline, strike: deco.strike,
        caps: tt === 'uppercase' ? 'all' : (cs.fontVariantCaps === 'small-caps' || cs.fontVariant === 'small-caps') ? 'small' : null,
        baseline: va === 'super' ? 30 : va === 'sub' ? -25 : 0,
        shadow: shadowOf(cs),
      };
      lastStyle = style;
      push(t, style);
    }
    // trailing spaces at the end of the block and before each break are not shown
    while (runs.length && /^[ ]*$/.test(runs[runs.length - 1].text) && ws.indexOf('pre') < 0) runs.pop();
    if (runs.length && ws.indexOf('pre') < 0) runs[runs.length - 1].text = runs[runs.length - 1].text.replace(/[ \n]+$/, '');
    for (const r of runs) { if (ws.indexOf('pre') < 0) r.text = r.text.replace(/ +\n/g, '\n'); delete r.key; }
    const clean = runs.filter(r => r.text !== '');
    if (!clean.map(r => r.text).join('').trim()) return null;

    // lines, from one rectangle per character
    const lines = [];
    const range = document.createRange();
    const geoOf = new Map();
    for (const p of parts) {
      if (!p.node) continue;
      const data = p.node.data;
      for (let i = 0; i < data.length; i++) {
        const code = data.charCodeAt(i);
        const step = code >= 0xd800 && code <= 0xdbff ? 2 : 1;
        const ch = data.slice(i, i + step);
        const space = /\s/.test(ch);       // a newline or tab the page draws as a space too
        range.setStart(p.node, i);
        range.setEnd(p.node, i + step);
        const rr = Array.from(range.getClientRects()).find(r => r.width > 0 || r.height > 0);
        i += step - 1;
        if (!rr) continue;
        const top = rr.top - r0.top, bottom = rr.bottom - r0.top;
        const cur = lines[lines.length - 1];
        const mid = (top + bottom) / 2;
        const same = cur && mid >= cur.top - 1 && mid <= cur.bottom + 1;
        if (!same && (space || !p.solid)) continue;          // a space never starts a line
        const g = geoOf.get(p) || {};
        const at = { left: rr.left - r0.left, right: rr.right - r0.left, line: same ? lines.length - 1 : lines.length };
        if (!g.first) g.first = at;
        g.last = at;
        geoOf.set(p, g);
        if (same) {
          cur.left = Math.min(cur.left, rr.left - r0.left);
          cur.right = Math.max(cur.right, rr.right - r0.left);
          cur.top = Math.min(cur.top, top); cur.bottom = Math.max(cur.bottom, bottom);
          if (!space) cur.text += ch;
          else if (!/ $/.test(cur.text)) cur.text += ' ';
        } else {
          if (cur) cur.text = cur.text.replace(/ +$/, '');
          lines.push({ left: rr.left - r0.left, right: rr.right - r0.left, top, bottom, text: ch });
        }
      }
    }
    if (!lines.length) return null;
    lines[lines.length - 1].text = lines[lines.length - 1].text.replace(/ +$/, '');
    // a gap between two pieces of one line that no character fills
    const gaps = [];
    let prev = null;
    parts.forEach((p, idx) => {
      if (p.br) { prev = null; return; }
      const g = geoOf.get(p);
      if (!g) return;
      if (prev && prev.g.last.line === g.first.line) {
        const gap = bcs.direction === 'rtl' ? prev.g.last.left - g.first.right : g.first.left - prev.g.last.right;
        const allow = Math.max(2, 0.3 * num(p.cs.fontSize)) + Math.max(0, num(prev.p.cs.letterSpacing));
        if (gap > allow) gaps.push(idx);
      }
      prev = { p, g };
    });

    const bl = num(bcs.borderLeftWidth), br = num(bcs.borderRightWidth);
    const bt = num(bcs.borderTopWidth), pl = num(bcs.paddingLeft), pr = num(bcs.paddingRight);
    const ptop = num(bcs.paddingTop);
    const anonymous = tight || (/flex|grid/.test(bcs.display) && block !== root);
    let x, w;
    if (anonymous) {
      x = Math.min(...lines.map(l => l.left));
      w = Math.max(...lines.map(l => l.right)) - x;
    } else {
      x = rect.left - r0.left + bl + pl;
      w = rect.width - bl - br - pl - pr;
    }
    const centre0 = (lines[0].top + lines[0].bottom) / 2;
    const normal = bcs.lineHeight === 'normal';
    let lh;
    if (!normal) lh = num(bcs.lineHeight);
    else if (lines.length > 1) lh = ((lines[lines.length - 1].top + lines[lines.length - 1].bottom) / 2 - centre0) / (lines.length - 1);
    else lh = lines[0].bottom - lines[0].top;
    if (!(lh > 0)) lh = num(bcs.fontSize) * 1.2;
    const contentTop = rect.top - r0.top + bt + ptop;
    let y = centre0 - lh / 2;
    if (!anonymous && Math.abs(contentTop - y) <= 2) y = contentTop;
    const h = lh * lines.length;
    let align = bcs.textAlign;
    const rtl = bcs.direction === 'rtl';
    if (align === 'start' || align === '-webkit-auto') align = rtl ? 'right' : 'left';
    else if (align === 'end') align = rtl ? 'left' : 'right';
    else if (align === '-webkit-left') align = 'left';
    else if (align === '-webkit-right') align = 'right';
    else if (align === '-webkit-center') align = 'center';
    if (!['left', 'right', 'center', 'justify'].includes(align)) align = 'left';
    const indent = (align === 'left' || align === 'justify') && !anonymous ? Math.max(0, lines[0].left - x) : 0;
    const nowrap = /^(nowrap|pre)$/.test(ws);
    return {
      box: [x, y, w, h], borderBox: [rect.left - r0.left, rect.top - r0.top, rect.width, rect.height],
      runs: clean, align: tight ? (bcs.direction === 'rtl' ? 'right' : 'left') : align,
      wrap: lines.length > 1 && !nowrap, lineHeight: lh, lineHeightNormal: normal, gaps,
      indent: indent > 0.5 ? indent : 0,
      lines: lines.map(l => ({ text: l.text, x: l.left - x, y: l.top - y, w: l.right - l.left, h: l.bottom - l.top })),
    };
  }

  const CJK = [[0x2e80, 0x9fff], [0xac00, 0xd7af], [0xf900, 0xfaff], [0xff00, 0xffef], [0x20000, 0x2fa1f]];
  const coversCjk = (range) => {
    if (!range || /^U\+0+-10FFFF$/i.test(range.trim())) return false;
    return range.split(',').some(part => {
      const m = /U\+([0-9a-f?]+)(?:-([0-9a-f]+))?/i.exec(part.trim());
      if (!m) return false;
      const lo = parseInt(m[1].replace(/\?/g, '0'), 16);
      const hi = m[2] ? parseInt(m[2], 16) : parseInt(m[1].replace(/\?/g, 'f'), 16);
      return CJK.some(([a, b]) => lo <= b && hi >= a);
    });
  };
  const webFonts = new Map();
  for (const f of document.fonts) {
    if (f.status !== 'loaded') continue;
    const fam = f.family.replace(/^["']|["']$/g, '');
    webFonts.set(fam, (webFonts.get(fam) || false) || coversCjk(f.unicodeRange));
  }
  // 3. Hide the measured text, as the last step (nothing can fail after it): a highlight
  //    over exactly those text nodes, and no shadow on their owners (elements below an
  //    owner whose text stays get their shadow back).
  if (hideNodes.length) {
    const shadows = [];
    for (const el of root.querySelectorAll('*')) {
      if (ownersWithShadow.has(el)) continue;
      let p = el.parentElement, under = false;
      for (; p && p !== root.parentElement; p = p.parentElement) if (ownersWithShadow.has(p)) { under = true; break; }
      if (!under) continue;
      const t = getComputedStyle(el).textShadow;
      if (t && t !== 'none') shadows.push([el, t]);
    }
    const ranges = hideNodes.map(n => { const r = document.createRange(); r.selectNodeContents(n); return r; });
    CSS.highlights.set(NAME, new Highlight(...ranges));
    let css = '::highlight(' + NAME + '){color:transparent;-webkit-text-fill-color:transparent;' +
      'text-decoration-color:transparent;-webkit-text-stroke-color:transparent;text-emphasis-color:transparent}' +
      '[data-pollinate-tl-noshadow]{text-shadow:none!important}';
    shadows.forEach(([el, t], i) => {
      el.setAttribute('data-pollinate-tl-shadow', String(i));
      css += '[data-pollinate-tl-shadow="' + i + '"]{text-shadow:' + t + '!important}';
    });
    for (const el of ownersWithShadow) el.setAttribute('data-pollinate-tl-noshadow', '');
    const style = document.createElement('style');
    style.id = NAME;
    style.textContent = css;
    document.head.appendChild(style);
  }

  return {
    schema: 1, slide: slideId, w: Math.round(r0.width), h: Math.round(r0.height),
    blocks: out, kept_as_picture: kept,
    web_fonts: Array.from(webFonts, ([family, cjk]) => ({ family, cjk })),
  };
}
"""

TEXT_LAYER_RESTORE_JS = r"""
() => {
  CSS.highlights.delete('pollinate-text-layer');
  const style = document.getElementById('pollinate-text-layer');
  if (style) style.remove();
  for (const el of document.querySelectorAll('[data-pollinate-tl-noshadow],[data-pollinate-tl-shadow]')) {
    el.removeAttribute('data-pollinate-tl-noshadow');
    el.removeAttribute('data-pollinate-tl-shadow');
  }
}
"""

TEXT_LAYER_DIR = "text-layer"


def _insert_head(text: str, snippet: str) -> str:
    m = re.search(r"</head\s*>", text, re.I)
    if m:
        return text[:m.start()] + snippet + "\n" + text[m.start():]
    return snippet + "\n" + text


DRIVER = Path(__file__).resolve().parent / "work_render_driver.mjs"
START_HANG_S = 180      # the driver loads Playwright and launches Chromium (its own cap: 60 s)
REQUEST_HANG_S = 300    # one request; Playwright's own cap is 60 s, but evaluate has none
_NO_ARG = object()


class RenderError(Exception):
    """A browser request failed during a render (the page's own error message)."""


def _runtime_module():
    """``core.feature_map.runtime``: as the backend interpreter has it, else from the
    backend folder this skill lives in (``<backend>/skills/s_pollinate/scripts``)."""
    try:
        from core.feature_map import runtime
        return runtime
    except ImportError:
        pass
    for parent in Path(__file__).resolve().parents:
        if (parent / "core" / "feature_map" / "runtime.py").is_file():
            sys.path.insert(0, str(parent))
            try:
                from core.feature_map import runtime
                return runtime
            except ImportError:
                break
    raise RenderEnvError(
        "the renderer needs SwarmAI's pinned browser runtime (core.feature_map.runtime), which "
        'cannot be imported here; run the script with "$SWARM_BACKEND_BIN" py')


def browser_runtime():
    """The pinned Node + Playwright + Chromium runtime, installed on first use.

    Raises RenderEnvError with the runtime's reason when it cannot be had.
    """
    runtime = _runtime_module()
    try:
        if (not os.environ.get("SWARM_FEATURE_MAP_RUNTIME")
                and not (runtime.runtime_dir() / "ready.json").is_file()):
            print("work_render: installing the pinned browser runtime "
                  "(a one-time download on first use)", file=sys.stderr)
        return runtime.ensure()
    except runtime.RuntimeUnavailable as exc:
        raise RenderEnvError(f"the pinned browser runtime is not available: {_one_line(exc.reason)}") from None
    except (ImportError, OSError) as exc:
        raise RenderEnvError(f"the pinned browser runtime is not available: {_one_line(str(exc))}") from None


# What the driver's Node and Chromium get from the caller's environment: what they need to
# run and lay out text (paths, temp, locale, time zone, fonts, libraries); nothing else, so
# no credential and no variable that changes how Node or Playwright behave reaches them.
_DRIVER_ENV = (
    "PATH", "HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP", "SystemRoot", "windir",
    "LOCALAPPDATA", "APPDATA", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TZ",
    "FONTCONFIG_FILE", "FONTCONFIG_PATH", "LD_LIBRARY_PATH", "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_DATA_DIRS",
)


def driver_env(rt) -> dict:
    """The driver's environment: the allowed caller variables, the runtime's own, and
    the pinned @playwright/test entry point."""
    env = {k: v for k, v in os.environ.items() if k in _DRIVER_ENV}
    env.update(rt.env())
    env["POLLINATE_PLAYWRIGHT"] = (Path(rt.playwright_pkg) / "index.mjs").resolve().as_uri()
    return env


def _one_line(text: str, limit: int = 600) -> str:
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())[:limit]


class _Browser:
    """One Chromium for a render, driven by ``work_render_driver.mjs`` on the pinned runtime.

    Every page the driver opens allows only the URLs it is given and ``data:``, ``blob:``
    and ``about:`` URLs; every other request, and every WebSocket, is blocked, and
    ``close`` returns them.
    """

    def __init__(self):
        rt = browser_runtime()
        env = driver_env(rt)
        self._err = tempfile.TemporaryFile()
        self._next = 0
        from core import process_group   # SwarmAI's py carries it
        try:
            # its own process group: _stop ends the driver with the Chromium it started
            self._proc = process_group.spawn(
                [str(rt.node), str(DRIVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=self._err, env=env, cwd=str(DRIVER.parent),
                text=True, encoding="utf-8", errors="replace")
        except OSError as exc:
            self._err.close()
            raise RenderEnvError(f"the pinned Node could not start: {exc}") from None
        self._replies: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        hello = self._reply(START_HANG_S)
        if not hello or not hello.get("ready"):
            reason = (hello or {}).get("error") or self._stderr_tail() or "the driver printed nothing"
            self._stop(kill=True)
            raise RenderEnvError(f"Chromium did not start ({_one_line(reason, 300)})")
        self.version = hello.get("version")

    def _read(self) -> None:
        stdout = self._proc.stdout
        try:
            for line in stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue            # not a reply (a stray print); replies are JSON objects
                if isinstance(msg, dict):
                    self._replies.put(msg)
        except (OSError, ValueError):
            pass                        # the stream was closed by _stop
        self._replies.put(None)         # the driver's stdout closed

    def _reply(self, wait_s: float):
        try:
            return self._replies.get(timeout=wait_s)
        except queue.Empty:
            return None

    def _stderr_tail(self) -> str:
        try:
            self._err.seek(0)
            text = self._err.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            return ""
        return _one_line("\n".join(text.strip().splitlines()[-4:]))

    def request(self, op: str, **fields):
        """Send one request and return its value; RenderError when it failed."""
        if self._proc is None:
            raise RenderError(f"the browser driver is closed ('{op}')")
        self._next += 1
        rid = self._next
        try:
            self._proc.stdin.write(json.dumps({"id": rid, "op": op, **fields}) + "\n")
            self._proc.stdin.flush()
        except OSError:
            pass                        # the driver is gone: the reply below says so
        try:
            msg = self._replies.get(timeout=REQUEST_HANG_S)
        except queue.Empty:
            self._stop(kill=True)
            raise RenderError(f"the browser driver did not answer '{op}' in {REQUEST_HANG_S}s") from None
        if msg is None:
            tail = self._stderr_tail()
            self._stop(kill=True)
            raise RenderError(f"the browser driver stopped during '{op}'" + (f": {tail}" if tail else ""))
        if msg.get("id") != rid:
            self._stop(kill=True)
            raise RenderError(f"the browser driver answered request {msg.get('id')} for request {rid}")
        if not msg.get("ok"):
            raise RenderError(msg.get("error") or f"'{op}' failed")
        return msg.get("value")

    def open(self, w: int, h: int, url: str, allowed: set, js: bool = True) -> "_Page":
        """Open ``url`` in a new w x h context and wait for load."""
        value = self.request("open", w=w, h=h, url=url, allowed=sorted(allowed), js=js)
        return _Page(self, value["page"])

    def close(self) -> list:
        """Stop the driver and Chromium; return the URLs that were blocked."""
        if self._proc is None:
            return []
        blocked = self.request("blocked") or []
        self._stop()
        return blocked

    def _stop(self, kill: bool = False) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        from core import process_group
        try:
            if kill:
                process_group.kill_group(proc, grace=0)
            else:
                proc.stdin.close()
            proc.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            process_group.kill_group(proc, grace=0)
        finally:
            process_group.release(proc)    # a Chromium the driver left behind ends too
            for stream in (proc.stdin, proc.stdout):
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
            self._err.close()


class _Page:
    """A page the driver opened (its own browser context)."""

    def __init__(self, browser: _Browser, page_id: int):
        self._b = browser
        self.id = page_id

    def evaluate(self, js: str, arg=_NO_ARG):
        fields = {"page": self.id, "js": js}
        if arg is not _NO_ARG:
            fields["arg"] = arg
        return self._b.request("eval", **fields)

    def bounding_box(self, selector: str, nth=None):
        return self._b.request("box", page=self.id, selector=selector, nth=nth)

    def count(self, selector: str) -> int:
        return int(self._b.request("count", page=self.id, selector=selector))

    def get_attribute(self, selector: str, nth: int, name: str):
        return self._b.request("attr", page=self.id, selector=selector, nth=nth, name=name)

    def add_style_tag(self, css: str) -> None:
        self._b.request("style", page=self.id, css=css)

    def emulate_media(self, media: str) -> None:
        self._b.request("media", page=self.id, media=media)

    def screenshot(self, selector=None, nth=None, full_page: bool = False, jpeg_quality=None) -> bytes:
        """PNG (or JPEG with ``jpeg_quality``) of the element or the page, animations off."""
        fields = {"page": self.id, "selector": selector, "nth": nth, "full_page": full_page,
                  "type": "jpeg" if jpeg_quality is not None else "png"}
        if jpeg_quality is not None:
            fields["quality"] = jpeg_quality
        return base64.b64decode(self._b.request("shot", **fields))

    def pdf(self, path: Path) -> None:
        self._b.request("pdf", page=self.id, path=str(Path(path).resolve()))

    def close(self) -> None:
        if self._b._proc is not None:
            self._b.request("close", page=self.id)


def _write_sheet(browser: _Browser, items: list, path: Path) -> None:
    """A contact sheet: every image in a grid, labelled 'page · id'."""
    cells = "".join(
        f'<figure><img src="{data_uri(png, "image/png")}"><figcaption>{html.escape(label)}</figcaption></figure>'
        for label, png in items)
    doc = ("<!doctype html><meta charset='utf-8'><style>"
           "body{margin:0;padding:24px;background:#e9e9ec;font:600 20px sans-serif;color:#222}"
           ".g{display:grid;grid-template-columns:repeat(4,480px);gap:20px}"
           "figure{margin:0;background:#fff;padding:8px;box-shadow:0 1px 3px #0003}"
           "img{display:block;width:100%;height:auto}figcaption{padding-top:6px}"
           f"</style><div class='g'>{cells}</div>")
    tmp = path.with_suffix(".html")
    tmp.write_text(doc, encoding="utf-8")
    try:
        url = tmp.resolve().as_uri()
        page = browser.open(2100, 800, url, {url})
        try:
            path.write_bytes(page.screenshot(full_page=True, jpeg_quality=82))
        finally:
            page.close()
    finally:
        tmp.unlink(missing_ok=True)


def _clear_outputs(out_dir: Path) -> None:
    """Remove only the files this renderer writes; leave anything else alone."""
    shutil.rmtree(out_dir / "slides", ignore_errors=True)
    shutil.rmtree(out_dir / TEXT_LAYER_DIR, ignore_errors=True)
    for pattern in ("deck.html", "deck.pdf", "deck.pptx", "poster.png", "poster@*.png",
                    "page.png", "page.html", "copy.md", "sheet.jpg"):
        for p in out_dir.glob(pattern):
            if p.is_file():
                p.unlink()


def render(src_root: Path, source_rel: str, kind: str, size: dict, out_dir: Path,
           review_dir, formats: list, probe_js=None, extra_sizes=None,
           text_layer: bool = False) -> dict:
    """Render one work source. Returns outputs (sha256), measure and findings.

    ``src_root`` is the folder the source and its local files live in; nothing
    outside it is read. ``review_dir`` gets ``sheet.jpg`` (None: no sheet).
    ``text_layer`` (decks only): also write ``out/text-layer/NN-<id>.json`` (the slide's
    measured text blocks, TEXT_LAYER_JS) and ``out/text-layer/NN-<id>.png`` (the slide
    with that text hidden), which the editable PPTX export reads.
    Raises RenderEnvError when the browser cannot run, RenderError when a browser
    request fails during the render.
    """
    src_root = Path(src_root).resolve()
    source = (src_root / source_rel).resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _clear_outputs(out_dir)
    if review_dir is not None:
        Path(review_dir).mkdir(parents=True, exist_ok=True)
        _clear_outputs(Path(review_dir))
    w, h = int(size["w"]), int(size["h"])
    findings: list = []
    outputs: dict = {}
    measures: list = []
    result = {"outputs": outputs, "measure": measures, "findings": findings,
              "probe": "craft_checks" if probe_js else "builtin"}

    if kind == "copy":
        dest = out_dir / "copy.md"
        shutil.copyfile(source, dest)
        outputs["md"] = sha256_file(dest)
        return result

    raw = read_text(source)
    if kind == "deck":
        raw = number_slides(raw)
    points = used_code_points(src_root, source, raw)
    text = Inliner(src_root, findings, points=points).html(raw, source.parent)
    if kind == "deck":
        text = _insert_head(text, _print_css(w, h) + _NOSCRIPT_CSS)
        doc = out_dir / "deck.html"
    elif kind == "page":
        doc = out_dir / "page.html"
    else:
        doc = out_dir / ".poster-capture.html"
    doc.write_bytes(text.encode("utf-8", "surrogateescape"))
    doc_url = doc.resolve().as_uri()
    probe = probe_js or BUILTIN_PROBE_JS

    browser = None
    blocked: list = []
    try:
        browser = _Browser()
        page = browser.open(w, h, doc_url, {doc_url})
        try:
            for fam in page.evaluate(_SETTLE_JS):
                findings.append(_finding("font_load", "fail", f"font '{fam}' failed to load", where=fam))
            if kind == "deck":
                _capture_deck(page, w, h, out_dir, doc, formats, findings, outputs, measures, probe,
                              text_layer)
            else:
                page.evaluate("() => document.body.setAttribute('data-slide-id', 'main')")
                if kind == "poster":
                    png = page.screenshot()
                    (out_dir / "poster.png").write_bytes(png)
                    outputs["poster"] = sha256_bytes(png)
                else:
                    png = page.screenshot(full_page=True)
                    (out_dir / "page.png").write_bytes(png)
                    outputs["page"] = sha256_bytes(png)
                    outputs["html"] = sha256_file(doc)
                measures.append(page.evaluate(probe, "main"))
        finally:
            page.close()
        if kind == "deck" and "html" in formats:
            _check_js_off(browser, w, h, doc, doc_url, findings)
        if kind == "poster":
            for extra in extra_sizes or []:
                ew, eh = int(extra["w"]), int(extra["h"])
                epage = browser.open(ew, eh, doc_url, {doc_url})
                try:
                    epage.evaluate(_SETTLE_JS)
                    png = epage.screenshot()
                finally:
                    epage.close()
                (out_dir / f"poster@{ew}x{eh}.png").write_bytes(png)
                outputs[f"poster@{ew}x{eh}"] = sha256_bytes(png)
        if review_dir is not None:
            items = []
            if kind == "deck":
                for i, p in enumerate(sorted((out_dir / "slides").glob("*.png")), 1):
                    items.append((f"{i} · {p.stem.split('-', 1)[1]}", p.read_bytes()))
            else:
                items = [(p.name, p.read_bytes()) for p in sorted(out_dir.glob("*.png"))]
            if items:
                _write_sheet(browser, items, Path(review_dir) / "sheet.jpg")
        blocked = browser.close()
    finally:
        if browser is not None:
            browser._stop(kill=True)    # a no-op after close(); stops the driver on an error
        if kind == "poster":
            doc.unlink(missing_ok=True)
    for url in blocked:
        findings.append(_finding(
            "blocked_request", "fail",
            f"the page asked for a file that is not part of the work, which is blocked: {url}. "
            "Save the file into the work and link it there.", where=url))
    if kind == "deck" and "html" not in formats:
        doc.unlink(missing_ok=True)
    return result


def _capture_deck(page, w, h, out_dir, doc, formats, findings, outputs, measures, probe,
                  text_layer=False):
    ids = page.evaluate(_MARK_SLIDES_JS)
    if not ids:
        findings.append(_finding("slides", "fail", "the deck has no <section> slides"))
        return
    page.add_style_tag(_CAPTURE_CSS)
    slides_dir = out_dir / "slides"
    slides_dir.mkdir(parents=True, exist_ok=True)
    layer_dir = out_dir / TEXT_LAYER_DIR
    if text_layer:
        layer_dir.mkdir(parents=True, exist_ok=True)
    shas, looks = {}, {}
    page.evaluate("() => document.body.setAttribute('data-pollinate-capture', '')")
    for i, sid in enumerate(ids):
        page.evaluate(_MARK_CURRENT_JS, i)
        page.evaluate(_SETTLE_JS)
        sel = f'[data-pollinate-index="{i}"]'
        box = page.bounding_box(sel)
        if not box or box["width"] < 1 or box["height"] < 1:
            findings.append(_finding("slide_size", "fail", "slide is not visible when rendered", sid))
            continue
        png = page.screenshot(sel)
        if round(box["width"]) != w or round(box["height"]) != h:
            findings.append(_finding(
                "slide_size", "fail",
                f"slide renders at {round(box['width'])}x{round(box['height'])}, the canvas is {w}x{h}", sid))
        if "png" in formats or "pptx" in formats:
            (slides_dir / f"{i + 1:02d}-{sid}.png").write_bytes(png)
        shas[sid] = sha256_bytes(png)
        looks[sid] = shas[sid]
        if page.evaluate(_HIDE_NUMBERS_JS, sel):
            try:
                looks[sid] = sha256_bytes(page.screenshot(sel))
            finally:
                page.evaluate(_SHOW_NUMBERS_JS, sel)
        measures.append(page.evaluate(probe, sid))
        if text_layer:
            _capture_text_layer(page, sel, sid, layer_dir / f"{i + 1:02d}-{sid}", findings)
    page.evaluate("() => document.body.removeAttribute('data-pollinate-capture')")
    outputs["slides"] = shas
    # each slide's picture without its generated slide numbers (equal to its PNG's hash when
    # it has none): what a reader sees of the slide itself
    outputs["looks"] = looks
    if "pdf" in formats:
        pdf = out_dir / "deck.pdf"
        page.emulate_media("print")
        page.pdf(pdf)
        page.emulate_media("screen")
        pages = _pdf_pages(pdf)
        if pages != len(ids):
            findings.append(_finding("pdf_pages", "fail", f"deck.pdf has {pages} pages, the deck has {len(ids)} slides"))
        outputs["pdf"] = sha256_file(pdf)
    if "html" in formats:
        outputs["html"] = sha256_file(doc)


def _capture_text_layer(page, sel: str, sid: str, stem: Path, findings: list) -> None:
    """Measure the slide's text, screenshot it with that text hidden, restore the page.

    Writes ``<stem>.json`` (the text layer) and ``<stem>.png`` (the background). The page
    is restored even when the screenshot fails, so later slides and the PDF are unchanged.
    """
    try:
        try:
            layer = page.evaluate(TEXT_LAYER_JS, sid)
            png = page.screenshot(sel)
        finally:
            page.evaluate(TEXT_LAYER_RESTORE_JS)
    except RenderError as exc:
        findings.append(_finding("text_layer", "fail",
                                 f"the slide's text could not be measured for the PPTX: {_one_line(str(exc), 300)}",
                                 sid))
        return
    if not isinstance(layer, dict):
        findings.append(_finding("text_layer", "fail", "the slide was not found to measure its text", sid))
        return
    stem.parent.joinpath(stem.name + ".json").write_text(
        json.dumps(layer, ensure_ascii=False, indent=1), encoding="utf-8")
    stem.parent.joinpath(stem.name + ".png").write_bytes(png)


_BLANK_LOOKS = 4          # screenshots of a slide before it counts as blank
_BLANK_PAUSE_S = 0.5      # between them: a frame scrolled into view paints a moment later


def _stays_blank(page, sel: str, i: int) -> bool:
    """True when the slide is blank in every look.

    The first screenshot after scrolling a slide into view can be taken before an embedded
    frame on it (a ``data:`` iframe, say) has painted: measured on a real deck, a slide was
    blank in the first look and complete one second later. A slide that is really blank
    stays blank in every look.
    """
    for look in range(_BLANK_LOOKS):
        if look:
            time.sleep(_BLANK_PAUSE_S)
        if not _is_blank(page.screenshot(sel, i)):
            return False
    return True


def _check_js_off(browser, w, h, doc, doc_url, findings):
    """Open deck.html with JavaScript disabled; every slide must show something."""
    page = browser.open(w, h, doc_url, {doc_url}, js=False)
    try:
        sel = "section:not(section section)"
        for i in range(page.count(sel)):
            sid = page.get_attribute(sel, i, "data-slide-id") or f"page {i + 1}"
            box = page.bounding_box(sel, i)
            if not box or box["width"] < 1 or box["height"] < 1 or _stays_blank(page, sel, i):
                findings.append(_finding(
                    "js_off_blank", "fail",
                    "this slide is blank in deck.html when JavaScript is off; "
                    "do not hide slides until a script runs", sid))
    finally:
        page.close()


def parse_size(value: str) -> dict:
    m = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", value or "")
    if not m:
        raise ValueError(f"size must look like 1920x1080, not '{value}'")
    return {"w": int(m.group(1)), "h": int(m.group(2))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render one HTML source for a quick look (no work, no version).")
    ap.add_argument("--src", required=True, help="the HTML file to render")
    ap.add_argument("--out", required=True, help="the folder to write outputs into")
    ap.add_argument("--kind", default="deck", choices=["deck", "poster", "page"])
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--formats", default="html,pdf,png")
    args = ap.parse_args(argv)
    src = Path(args.src)
    if not src.is_file():
        print(f"error: {src} is not a file", file=sys.stderr)
        return 2
    try:
        size = parse_size(args.size)
        res = render(src.parent, src.name, args.kind, size, Path(args.out), Path(args.out),
                     [f.strip() for f in args.formats.split(",") if f.strip()])
    except (RenderEnvError, RenderError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for m in res["measure"]:
        res["findings"].extend(builtin_evaluate(m, size))
    print(json.dumps({"outputs": res["outputs"], "findings": res["findings"]}, indent=1, ensure_ascii=False))
    return 1 if any(f["level"] == "fail" for f in res["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
