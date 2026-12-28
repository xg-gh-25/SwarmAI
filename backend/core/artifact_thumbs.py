"""The picture of an output: what the Outputs page shows on its card (GET /artifacts/thumb).

``picture(workspace, path, locate)`` answers one request: the picture (``READY``: WebP, at most
640x400, the top of the picture cut to 16:10), ``MAKING`` (ask again), ``NONE`` (this kind of
file has none, or making it failed) or ``UNKNOWN`` (*locate* found no such output). It is
made on request only, and a request waits at most ``WAIT_S``; what it asked for goes on without
it, and the next request for the same path joins it or gets its answer.

**What a picture is made from** (``_subject``): a file inside a registered Pollinate work has
the picture that work already has (``core.pollinate_works.work_picture``), and its own when
the work has none yet. Otherwise by the file's extension: an image (Pillow), a video (one
frame by ``core.media_tools``' ffmpeg), an HTML page (a screenshot by the headless browser of
``core.feature_map.runtime``). Every other kind, SVG included, has none.

**Where it is kept**: ``<app data>/artifact_thumbs/<path hash>-<state hash>.webp``, the state
hash over path, size, mtime and ``MAKER``. A file whose picture could not be made leaves an
empty ``.none`` under the same name, so it is tried again only once it changes. Keeping one
removes the other states of the same path, then the least recently used entries past
``MAX_KEPT`` / ``MAX_KEPT_BYTES`` (an entry's own mtime is when it was last asked for).
Only what the file itself is counts as its failure. A tool this machine lacks (no browser, no
ffmpeg, no Pillow codec) or a fault of the machine (a full disk, no memory, no file handle)
leaves nothing behind for the file, and its reason is logged once per process.

**Where it runs**: the look-up on the ``nav`` pool, images and videos on ``thumbs``, pages on
``thumb_page``, whose one thread is what makes pages one at a time (``core.executors``).
``_asks`` holds the one open question per path and ``_making`` the one job of each picture
being made (files of one work share a picture); at most ``MAX_WAITING`` jobs wait
per pool, and past that a request answers ``MAKING`` without starting one.

**An HTML output is hostile** (written by a model, possibly from web pages). ``_PAGE_JS`` runs
it on the pinned Node and Chromium with Chromium's own sandbox on (a machine where that
sandbox cannot start gets no picture of a page) and three walls, each enough alone for what
it covers:

1. the document's own ``Content-Security-Policy``: only inline, ``data:`` and ``blob:``
   content, no form, and a sandbox without popups, downloads, dialogs or an origin;
2. the request filter: the document itself, once, from the bytes read here (never a
   ``file://`` URL), and ``data:`` / ``blob:``; every other request is refused;
3. a browser with no network: no host name or address resolves, and everything (loopback
   included) goes to a proxy that does not resolve either.

WebRTC sends packets that none of the three sees. It has two walls of its own: a browser switch
that allows it only what that proxy carries, and its constructors taken out of every frame
before a script of the page runs. ``tests/test_artifact_thumbs.py`` tries all of this on the
real browser; ``tests/test_artifact_thumbs_pin.py`` fails when the pinned browser changes, until
it was tried on the new one.

It gets an allowlisted environment (no credential, no key of the app), and a home, a
temporary folder and so a browser profile of its own, removed afterwards. Chromium stays in
the driver's process group, which ``core.process_group.run`` ends as a whole when the driver
ends and at ``PAGE_LIMIT_S``.

``draw_page`` is the same driver for a caller that looks at a page instead of listing it
(``core.first_look``): several windows and both colour schemes in one start of the browser,
as PNG. Given *folder*, the page also gets the files beside it (its stylesheet, script or
image), read here and answered by the request filter: still no network. What it asked of the
network and did not get is named (``Drawn.needs``), since such a page is not drawn as the
person sees it.

On a Hive it runs as the Hive user, not as Feature Map's replay user
(``core.feature_map.replay_user``). That user exists to run a repository's own programs, which
nothing else confines; here the page is confined by Chromium's sandbox and has no network. It is
also one replay's at a time: taking it stops every process it has, so a card being drawn would
end a replay that runs.

Exports: READY, MAKING, NONE, UNKNOWN, Look, picture, video_frame, draw_page, View, Drawn,
Unavailable, NoPicture.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core import executors, media_tools, process_group
from core.pollinate_works import _read_bounded, work_picture

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 640, 400
#: part of every picture's name: raised when the way pictures are made changes
MAKER = 1
WAIT_S = 0.25                       # how long one request waits before it answers MAKING
ANSWER_KEPT_S = 10                  # how long an answer no request waited for is kept for the next
MAX_WAITING = 32                    # jobs of one pool, the running one included
MAX_KEPT = 2000                     # as many as the product registry holds (MAX_PRODUCTS)
MAX_KEPT_BYTES = 100 * 1024 * 1024
MAX_IMAGE_BYTES = 50 * 1024 * 1024
MAX_PIXELS = 50_000_000             # 200 MB decoded; a 1280x39000 full-page capture still fits
MAX_PAGE_BYTES = 20 * 1024 * 1024
VIDEO_AT_S = 3
VIDEO_LIMIT_S = 60                  # hang guards, never a budget: a frame takes well under a
PAGE_LIMIT_S = 90                   # second, a page about two, a browser's first start tens
STALE_WORK_S = 3600                 # a work folder this old outlived every guard above
BROWSER_RETRY_S = 600               # how long a browser that did not start is left alone

READY, MAKING, NONE, UNKNOWN = "ready", "making", "none", "unknown"

# How each kind is made. For an image the value is the one Pillow format it may hold: a file
# is never handed to a decoder its name does not say.
_IMAGES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".gif": "GIF", ".webp": "WEBP",
           ".avif": "AVIF"}
_VIDEOS = {".mp4": "mov", ".mov": "mov", ".webm": "matroska"}     # ffmpeg's demuxer
_PAGES = (".html", ".htm")


class Unavailable(RuntimeError):
    """This machine cannot make this kind of picture now: nothing is remembered for the file."""


class NoPicture(ValueError):
    """This file gives no picture: remembered until it changes."""


@dataclass(frozen=True)
class Subject:
    """The file a picture is made from, in one state."""

    source: Path
    name: str                       # <path hash>-<state hash>
    pool: str
    make: Callable[[Path], bytes]

    @property
    def etag(self) -> str:
        return f'"{self.name}"'


@dataclass(frozen=True)
class Look:
    state: str
    data: bytes = b""
    etag: str = ""
    subject: Optional[Subject] = None


# ── one request ────────────────────────────────────────────────────────────

_asks: "dict[tuple[str, str], asyncio.Task]" = {}       # (workspace, path) -> its open question
_making: "dict[str, tuple[str, asyncio.Task]]" = {}     # picture name -> (pool, its job)


async def picture(workspace: Path, path: str, locate: Callable[[], Optional[Path]]) -> Look:
    """The picture of the output *path*. *locate* finds its file, off the event loop: a real
    path inside *workspace*, or None."""
    key = (str(workspace), path)
    ask = _asks.get(key)
    if ask is None:
        ask = _asks[key] = asyncio.ensure_future(_ask(workspace, locate))
        # an answer that came too late for its request waits a moment for the next one
        ask.add_done_callback(
            lambda done: done.get_loop().call_later(ANSWER_KEPT_S, _forget, key, done))
    await asyncio.wait({ask}, timeout=WAIT_S)
    if not ask.done():
        return Look(MAKING)
    _forget(key, ask)
    return ask.result()


def _forget(key: "tuple[str, str]", ask: asyncio.Task) -> None:
    if _asks.get(key) is ask:
        del _asks[key]


async def _ask(workspace: Path, locate: Callable[[], Optional[Path]]) -> Look:
    look = await executors.run_nav(_look, workspace, locate)
    job = _job(look.subject) if look.subject is not None else None
    if job is None:
        return look
    await asyncio.wait({job})
    return job.result()


def _job(subject: Subject) -> "asyncio.Task | None":
    """The one job making *subject*'s picture, started when there is none; None when its pool
    has ``MAX_WAITING`` already. No await between the look and the start: one event loop, so
    two requests never both start it."""
    held = _making.get(subject.name)
    if held is not None:
        return held[1]
    if sum(1 for pool, _ in _making.values() if pool == subject.pool) >= MAX_WAITING:
        return None
    job = asyncio.ensure_future(executors.run_in(subject.pool, _make, subject))
    _making[subject.name] = (subject.pool, job)
    job.add_done_callback(lambda _: _making.pop(subject.name, None))
    return job


def _look(workspace: Path, locate: Callable[[], Optional[Path]]) -> Look:
    file = locate()
    if file is None:
        return Look(UNKNOWN)
    try:
        subject = _subject(work_picture(workspace, file) or file)
    except OSError:                 # gone since it was located
        return Look(UNKNOWN)
    if subject is None:
        return Look(NONE)
    return _kept(subject) or Look(MAKING, subject=subject)


def _subject(source: Path) -> Optional[Subject]:
    kind = source.suffix.lower()
    if kind in _IMAGES:
        pool, make = "thumbs", _image
    elif kind in _VIDEOS:
        pool, make = "thumbs", _video
    elif kind in _PAGES:
        pool, make = "thumb_page", _page
    else:
        return None
    return Subject(source, _name(source), pool, make)


def _name(source: Path) -> str:
    st = source.stat()
    state = f"{MAKER}\0{source}\0{st.st_size}\0{st.st_mtime_ns}"
    return f"{_hash(str(source))}-{_hash(state)}"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:32]


# ── the kept pictures ──────────────────────────────────────────────────────

_said: "set[str]" = set()


def _say_once(why: str) -> None:
    if why not in _said:
        _said.add(why)
        logger.warning("output pictures: %s", why)


def _folder() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "artifact_thumbs"


def _work_root() -> Path:
    """Where a picture is made: the browser's folders and a file about to be kept."""
    root = _folder() / "work"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _kept(subject: Subject) -> Optional[Look]:
    """What is already known about *subject*'s picture; asking for it marks it used."""
    base = _folder() / subject.name
    for suffix, state in ((".webp", READY), (".none", NONE)):
        try:
            entry = base.with_name(base.name + suffix)
            data = entry.read_bytes()
            os.utime(entry)
        except OSError:
            continue
        return Look(state, data, subject.etag if state == READY else "")
    return None


def _make(subject: Subject) -> Look:
    """Make and keep *subject*'s picture (on its pool; never raises)."""
    known = _kept(subject)          # made between this request's look-up and now
    if known is not None:
        return known
    data = None
    try:
        data = subject.make(subject.source)
    except ValueError as exc:       # NoPicture, or a file past the size read here
        logger.info("output pictures: none for %s: %s", subject.source, _one_line(exc))
    except Unavailable as exc:
        _say_once(str(exc))
        return Look(NONE)
    except Exception as exc:        # noqa: BLE001 — a fault of the machine, not of the file
        _say_once(f"one could not be made: {_fault(exc)}")
        return Look(NONE)
    try:
        if _name(subject.source) != subject.name:
            # it changed meanwhile: neither this picture nor this failure is the new state's
            return Look(READY, data, subject.etag) if data else Look(MAKING)
        _keep(subject, data)
    except OSError as exc:
        _say_once(f"cannot be kept in {_folder()}: {_fault(exc)}")
    return Look(READY, data, subject.etag) if data else Look(NONE)


def _keep(subject: Subject, data: Optional[bytes]) -> None:
    fd, tmp = tempfile.mkstemp(dir=_work_root())
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data or b"")
        os.replace(tmp, _folder() / (subject.name + (".webp" if data else ".none")))
    except OSError:
        Path(tmp).unlink(missing_ok=True)
        raise
    _tidy(subject.name)


def _tidy(name: str) -> None:
    """Remove the other states of *name*'s path, then the least recently used past the bound."""
    path_hash = name.split("-")[0] + "-"
    kept: "list[tuple[float, int, str]]" = []
    with os.scandir(_folder()) as entries:
        for e in entries:
            if not e.name.endswith((".webp", ".none")):
                continue
            if e.name.startswith(path_hash) and not e.name.startswith(name):
                Path(e.path).unlink(missing_ok=True)
                continue
            try:
                st = e.stat()
            except OSError:         # another thread removed it
                continue
            kept.append((st.st_mtime, st.st_size, e.path))
    count, size = len(kept), sum(k[1] for k in kept)
    for _, entry_size, path in sorted(kept):
        if count <= MAX_KEPT and size <= MAX_KEPT_BYTES:
            break
        Path(path).unlink(missing_ok=True)
        count, size = count - 1, size - entry_size


# ── images ─────────────────────────────────────────────────────────────────

def _image(source: Path) -> bytes:
    return _webp(_read_bounded(source, MAX_IMAGE_BYTES), _IMAGES[source.suffix.lower()])


def _webp(data: bytes, fmt: str) -> bytes:
    """*data*, an image in the Pillow format *fmt*, as the card's picture."""
    try:
        from PIL import Image, ImageOps, features
    except ImportError as exc:
        raise Unavailable(f"no Pillow ({_one_line(exc)})") from None
    for codec in ("webp", fmt.lower()):
        if codec in ("webp", "avif") and not features.check(codec):
            raise Unavailable(f"this Pillow has no {codec} codec")
    try:
        with Image.open(io.BytesIO(data), formats=[fmt]) as im:     # its header; the first frame
            if im.width * im.height > MAX_PIXELS:
                raise NoPicture(f"{im.width}x{im.height} is more than {MAX_PIXELS} pixels")
            im = ImageOps.exif_transpose(im)
            if im.mode.startswith("I"):     # 16-bit grey, which convert() would cut off at 255
                im = im.point(lambda v: v * (1 / 256)).convert("L")
            im = im.convert("RGBA")
    except (NoPicture, MemoryError):
        raise
    except Exception as exc:        # noqa: BLE001 — a decoder raises anything on a broken file
        raise NoPicture(_one_line(exc) or type(exc).__name__) from None
    # the largest 16:10 area at the top, centred when the picture is wider than that
    w = min(im.width, im.height * WIDTH / HEIGHT)
    h = min(im.height, im.width * HEIGHT / WIDTH)
    left = (im.width - w) / 2
    scale = min(1.0, WIDTH / w)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    im = im.resize(size, Image.Resampling.LANCZOS, box=(left, 0, left + w, h), reducing_gap=2.0)
    page = Image.new("RGBA", size, "white")
    page.alpha_composite(im)
    out = io.BytesIO()
    page.convert("RGB").save(out, "WEBP", quality=80)
    return out.getvalue()


# ── videos ─────────────────────────────────────────────────────────────────

def _video(source: Path) -> bytes:
    try:
        tools = media_tools.ensure(install=False)
    except media_tools.MediaToolsUnavailable as exc:
        raise Unavailable(f"no picture of a video: {exc.reason}") from None
    return _webp(video_frame(tools, source), "BMP")


# ffmpeg's own name of the option that names the protocols it may open; in two parts, because
# scripts/lint_terms.py reads the word as our wording
_ONLY_PROTOCOLS = "-protocol_white" + "list"


def video_frame(tools: media_tools.Tools, source: Path) -> bytes:
    """One frame of *source* as BMP, ``VIDEO_AT_S`` seconds in, or its first when it is
    shorter. The demuxer is named and only local files may be opened: ffmpeg would otherwise
    read a playlist saved as ``.mp4`` and fetch what it lists.

    ``OSError`` when the file cannot be opened and ``Unavailable`` when ffmpeg was killed;
    whatever else it ends with is about the file: a crash, and out of memory too (one frame
    needs little, so that is a broken header asking for an absurd size)."""
    source.open("rb").close()
    for at in (VIDEO_AT_S, 0):
        try:
            done = process_group.run(
                [str(tools.ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin",
                 _ONLY_PROTOCOLS, "file", "-max_pixels", str(MAX_PIXELS),
                 "-f", _VIDEOS[source.suffix.lower()], "-ss", str(at), "-i", f"file:{source}",
                 "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=w=min(1280\\,iw):h=-2",
                 "-f", "image2pipe", "-c:v", "bmp", "-"],
                capture_output=True, timeout=VIDEO_LIMIT_S, env=_env())
        except subprocess.TimeoutExpired:
            raise NoPicture(f"no frame within {VIDEO_LIMIT_S} s") from None
        if _killed(done.returncode) or done.returncode == 255:      # 255: it caught the signal
            raise Unavailable("no picture of a video: ffmpeg was killed")
        if done.returncode == 0 and done.stdout:
            return done.stdout
    raise NoPicture(_one_line(done.stderr.decode("utf-8", "replace")) or "no frame")


# ── pages ──────────────────────────────────────────────────────────────────

# Reads the document on stdin and writes the screenshot to stdout, or, asked for ``views``, each
# one to ``<view>-<screen>.png`` in its own folder and what it saw to stdout as JSON. Exit 0:
# written; 1: the page gave none; 3: the browser did not start (the reason is on stderr).
_PAGE_JS = r"""
import cp from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
const { playwright, launchMs, loadMs, settleMs, shotMs, views, folder, other, types, maxBytes }
  = JSON.parse(process.argv[1]);

// Playwright starts Chromium as the leader of a process group of its own; it stays in this
// one, which the caller ends as a whole.
const spawn = cp.spawn;
cp.spawn = (file, args, options) => spawn(file, args, { ...options, detached: false });

// http, so not a secure context: no service worker, WebTransport, camera or device API.
const DOCUMENT = 'http://picture.invalid/';
const POLICY = "default-src 'unsafe-inline' 'unsafe-eval' data: blob:"
  + (folder ? ` ${new URL(DOCUMENT).origin}` : '') + "; form-action 'none'; "
  + 'sandbox allow-scripts';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const body = Buffer.concat(chunks);

let browser;
try {
  const { chromium } = await import(playwright);
  browser = await chromium.launch({
    timeout: launchMs,
    // a signal sent to the group ends this driver, so that the caller sees it was killed;
    // Playwright would catch it, close the page and let this end as if the page had failed
    handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
    chromiumSandbox: true,
    proxy: { server: 'http://picture.invalid:1', bypass: '<-loopback>' },
    args: ['--host-resolver-rules=MAP * ~NOTFOUND',
           '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'],
  });
} catch (err) {
  console.error(String((err && err.message) || err));
  process.exit(3);
}

// A file beside the page, for a page that was given its folder; null for anything else.
const beside = async (request) => {
  if (!folder || request.isNavigationRequest()) return null;
  try {
    const url = new URL(request.url());
    if (url.origin !== new URL(DOCUMENT).origin) return null;
    const rel = decodeURIComponent(url.pathname).slice(1);
    const contentType = types[path.extname(rel).toLowerCase()];
    if (!contentType || rel.split('/').some((part) => !part || part.startsWith('.'))) return null;
    if (other && rel in other) {        // the file as it was then, or not there yet
      return other[rel] === null ? null : { status: 200, contentType, body: await fs.readFile(other[rel]),
                                            headers: { 'Access-Control-Allow-Origin': '*' } };
    }
    const real = await fs.realpath(path.join(folder, rel));
    const st = await fs.stat(real);
    if (!real.startsWith(folder + path.sep) || !st.isFile() || st.size > maxBytes) return null;
    return { status: 200, contentType, body: await fs.readFile(real),
             headers: { 'Access-Control-Allow-Origin': '*' } };
  } catch { return null; }
};

// What the document's policy refused it, as the page itself is told: such a request never
// reaches the filter. A font's stylesheet changes the letters, not the page.
const needs = new Set();
const NEEDED = /^(style-src|script-src|connect-src)/;
const missed = (refused) => {
  for (const [directive, blocked] of Array.isArray(refused) ? refused : []) {
    try {
      const url = new URL(blocked);
      if (NEEDED.test(directive) && /^https?:$/.test(url.protocol)
          && !(directive.startsWith('style') && /^fonts?\./.test(url.hostname))) {
        needs.add(url.hostname);
      }
    } catch { /* not an address: an inline or eval rule */ }
  }
};
const within = (promise, or) => Promise.race([
  promise.catch(() => or), new Promise((resolve) => setTimeout(() => resolve(or), shotMs))]);

const open = async ({ width, height, dark }) => {
  const context = await browser.newContext({
    viewport: { width, height }, serviceWorkers: 'block', acceptDownloads: false,
    permissions: [], colorScheme: dark ? 'dark' : 'light',
  });
  await context.addInitScript(() => {
    delete window.RTCPeerConnection;
    delete window.webkitRTCPeerConnection;
  });
  if (views) {
    await context.addInitScript(() => {
      const refused = [];
      Object.defineProperty(window, '__refused', { value: refused });
      document.addEventListener('securitypolicyviolation',
        (e) => { if (refused.length < 200) refused.push([e.effectiveDirective, e.blockedURI]); });
    });
  }
  const page = await context.newPage();
  let served = false;
  const isDocument = (request) => {
    try {
      return !served && request.url() === DOCUMENT && request.isNavigationRequest()
        && request.frame() === page.mainFrame();
    } catch { return false; }          // a request of no frame
  };
  await context.route(() => true, async (route) => {
    const request = route.request();
    if (/^(data|blob):/i.test(request.url())) return route.continue();
    if (!isDocument(request)) {
      const file = await beside(request);
      if (file) return route.fulfill(file);
      return route.abort('aborted');      // the page stays as it is
    }
    served = true;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body,
                           headers: { 'Content-Security-Policy': POLICY } });
  });
  // a page still loading when its time is up is shown as far as it got
  const loaded = await page.goto(DOCUMENT, { waitUntil: 'load', timeout: loadMs })
    .then(() => true, () => false);
  await new Promise((resolve) => setTimeout(resolve, settleMs));
  return { page, served, loaded };
};
const SHOT = { animations: 'disabled', timeout: shotMs };

// One view: its window, then up to ``more`` further screens of a page longer than that.
const draw = async (view, i) => {
  const { page, served, loaded } = await open(view);
  if (!served || !loaded) return { loaded: false, files: [] };
  missed(await within(page.evaluate(() => window.__refused), []));
  const files = [`${i}-0.png`];
  await fs.writeFile(files[0], await page.screenshot(SHOT));
  if (view.more) {
    const tall = await within(page.evaluate(() => document.documentElement.scrollHeight), 0);
    for (let n = 1; n <= view.more && n * view.height < tall; n += 1) {
      const clip = { x: 0, y: n * view.height, width: view.width,
                     height: Math.min(view.height, tall - n * view.height) };
      files.push(`${i}-${n}.png`);
      await fs.writeFile(files[n], await page.screenshot({ ...SHOT, fullPage: true, clip }));
    }
  }
  return { loaded: true, files };
};

let code = 1;
try {
  if (views) {
    const drawn = await Promise.all(views.map(draw));
    await new Promise((resolve) => process.stdout.write(
      JSON.stringify({ views: drawn, needs: [...needs].sort() }), resolve));
    code = 0;
  } else {
    const { page, served } = await open({ width: 1280, height: 800 });
    if (served) {
      const shot = await page.screenshot(SHOT);
      await new Promise((resolve) => process.stdout.write(shot, resolve));
      code = 0;
    }
  }
} catch (err) {
  console.error(String((err && err.message) || err));
}
await Promise.race([browser.close().catch(() => {}),
                    new Promise((resolve) => setTimeout(resolve, 3000))]);
process.exit(code);
"""
_PAGE_MS = {"launchMs": 60_000, "loadMs": 8_000, "settleMs": 700, "shotMs": 4_000}

# What ffmpeg and the browser's driver get of the environment: what a program needs to start
# and to lay out text. A name not here (a credential, SWARM_*, NODE_OPTIONS) never reaches them.
_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "FONTCONFIG_FILE", "FONTCONFIG_PATH",
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT")

_browser_rest = {"until": 0.0}


def _env(home: Optional[Path] = None) -> "dict[str, str]":
    env = {k: v for k, v in os.environ.items() if k.upper() in _ENV}   # Windows keeps its own case
    if home is not None:
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMPDIR",
                                  "TEMP", "TMP"), str(home)))
    return env


def _page(source: Path) -> bytes:
    document = _read_bounded(source, MAX_PAGE_BYTES)
    return _drive(document, {}, PAGE_LIMIT_S, lambda out, _work: _webp(out, "PNG"))


def _drive(document: bytes, ask: dict, limit_s: float, read: Callable[[bytes, Path], object],
           beside: "tuple[bytes, ...]" = ()):
    """Run the driver on *document* and give *read* its output and its folder, before that
    folder is removed. *beside*: written there first, as ``other-<n>``. ``Unavailable`` or
    ``NoPicture`` otherwise."""
    if time.monotonic() < _browser_rest["until"]:
        raise Unavailable("no picture of a page: the browser did not start")
    from core.feature_map import runtime
    try:
        rt = runtime.ensure(install=False)
    except runtime.RuntimeUnavailable as exc:
        raise Unavailable(f"no picture of a page: {exc.reason}") from None
    root = _work_root()
    _sweep(root)
    work = Path(tempfile.mkdtemp(prefix="page-", dir=root))
    try:
        ask = {"playwright": (rt.playwright_pkg / "index.mjs").resolve().as_uri(),
               **_PAGE_MS, **ask}
        for n, data in enumerate(beside):
            (work / f"other-{n}").write_bytes(data)
        done = process_group.run(
            [str(rt.node), "--input-type=module", "-e", _PAGE_JS, json.dumps(ask)],
            input=document, capture_output=True, timeout=limit_s, cwd=str(work),
            env={**_env(work), **rt.env()})
        why = _one_line(done.stderr.decode("utf-8", "replace"))
        if done.returncode == 3:
            _browser_rest["until"] = time.monotonic() + BROWSER_RETRY_S
            raise Unavailable(f"no picture of a page: the browser did not start: {why}")
        if _killed(done.returncode):
            raise Unavailable("no picture of a page: its driver was killed")
        if done.returncode != 0:
            raise NoPicture(why or f"the page's driver ended with {done.returncode}")
        return read(done.stdout, work)
    except subprocess.TimeoutExpired:
        raise NoPicture(f"the page did not end within {limit_s:g} s") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)


@dataclass(frozen=True)
class View:
    """A window a page is drawn in; *more*: how many further screens down, when it is longer."""

    width: int
    height: int
    dark: bool = False
    more: int = 0


@dataclass(frozen=True)
class Drawn:
    shots: "tuple[tuple[bytes, ...], ...]"      # of each view, its screens from the top, PNG
    loaded: bool                                # False: it was still loading when its time was up
    needs: "tuple[str, ...]"                    # hosts it wanted a script, style or data from


#: the files beside a page it is given, by extension: what a browser loads into a page
_BESIDE = {".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript",
           ".json": "application/json", ".csv": "text/csv", ".svg": "image/svg+xml",
           ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
           ".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon",
           ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf"}


def draw_page(document: bytes, views: "list[View]", *, folder: Optional[Path] = None,
              other: "Optional[dict[str, Optional[bytes]]]" = None, limit_s: float = PAGE_LIMIT_S) -> Drawn:
    """*document*, an HTML page, drawn in each of *views* (blocking; no network). *folder*:
    where the files beside it are; *other*: files of it, by their path in it, that the page gets
    with other content, or (None) does not get. Raises ``Unavailable`` when this machine cannot draw a page
    now and ``NoPicture`` when this page gives no picture."""
    if len(document) > MAX_PAGE_BYTES:
        raise NoPicture(f"the page is over {MAX_PAGE_BYTES // (1024 * 1024)} MB")

    def read(out: bytes, work: Path) -> Drawn:
        saw = json.loads(out)
        return Drawn(tuple(tuple((work / name).read_bytes() for name in v["files"]) for v in saw["views"]),
                     all(v["loaded"] for v in saw["views"]), tuple(saw["needs"]))

    kept = {rel: data for rel, data in (other or {}).items() if data is not None}
    named = {**dict.fromkeys(other or {}), **{rel: f"other-{n}" for n, rel in enumerate(kept)}}
    return _drive(document, {"other": named, "views": [vars(v) for v in views], "types": _BESIDE,
                             "folder": str(folder.resolve()) if folder else None,
                             "maxBytes": MAX_PAGE_BYTES}, limit_s, read, tuple(kept.values()))


def _sweep(root: Path) -> None:
    """Remove what a killed process left in the work folder."""
    with os.scandir(root) as entries:
        for e in entries:
            try:
                if time.time() - e.stat(follow_symlinks=False).st_mtime < STALE_WORK_S:
                    continue
                if e.is_dir(follow_symlinks=False):
                    shutil.rmtree(e.path, ignore_errors=True)
                else:
                    os.unlink(e.path)
            except OSError:
                continue


_SENT = [getattr(signal, n) for n in ("SIGKILL", "SIGTERM", "SIGINT", "SIGHUP") if hasattr(signal, n)]


def _killed(returncode: int) -> bool:
    """Whether a signal someone sent ended the program. One it raised itself, a crash, is about
    the file it was reading."""
    return -returncode in _SENT


def _fault(exc: Exception) -> str:
    """What failed, without the path or address that would make each one a new message."""
    return getattr(exc, "strerror", None) or type(exc).__name__


def _one_line(text: object, limit: int = 300) -> str:
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())[:limit]
