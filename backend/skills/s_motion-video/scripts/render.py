#!/usr/bin/env python3
"""Render scene pages (HTML + paused GSAP timeline) frame-exact to MP4.

  render.py --project P                 render every scene whose fingerprint changed -> build/<id>.mp4
  render.py --project P --scene S03     one scene
  render.py --project P --preview       3 stills per scene (start/middle/end) -> review/<id>-{a,b,c}.jpg, no video
  render.py --project P --join          render, then join -> build/picture.mp4 (cut = concat, fade = 0.4 s xfade;
                                        only the fade frames are re-encoded, everything else is stream-copied)
  render.py --project P --final         render, join, mux build/mix.wav -> out/<slug>.mp4
Options: --jobs N (scenes in parallel, default 3), --force (ignore fingerprints).

How a frame is made: a local HTTP server on 127.0.0.1 serves /skill/ (runtime, references) and /project/
(the project dir). Headless Chromium opens /project/scenes/<id>.html with window.__MV_DATA injected, waits for
window.__mvReady, then for frame i awaits window.__mvSeek(i/fps) and captures a JPEG (q92) that is piped to ffmpeg.
Every request that is not to the local server is aborted (pages cannot reach the network).

The browser is SwarmAI's pinned runtime (backend/core/feature_map/runtime.py: Node, @playwright/test and the
Chromium headless shell, installed on first use into the app data folder, checksummed); there is no Python
Playwright. render_driver.mjs next to this file runs on that Node and drives Chromium; this module starts it
once per run and sends it JSON-line requests (Browser), one page per scene, --jobs scenes at a time. Run every
script as "$SWARM_BACKEND_BIN" py "$SKILL_DIR/scripts/render.py" ...; a runtime that cannot be had or a
Chromium that does not start is an environment error (exit 2, the reason in one line).

Fade transitions keep the film length = sum of scene durations: the outgoing scene gets a 0.4 s tail
(build/<id>.tail.mp4) = its last frame frozen, with the NEXT scene's caption already in the caption box, and the
join cross-fades that tail into the first 0.4 s of the next scene (xfade offset = end of the outgoing scene).
So the next scene starts exactly at its audio time, and the caption box never shows two lines blended.

How the join stays fast and lossless: every scene encode carries a keyframe at the fade length (frame 12 at 30 fps).
A fade is encoded as its own short segment (the xfade of the tail with the next scene's first frames, same encoder
settings and colour tags); the scenes are stream-copied around it, the next scene entering at that keyframe. The
joined file is checked (frame count, timestamps, codec parameters, one full decode). The whole film is re-encoded
in one filter graph only when the segments' codec parameters differ, a fade leads into a scene not longer than the
fade, or the check fails; the log says which. A scene encoded without that keyframe is still joined exactly: its fade
segment runs on to the scene's next keyframe.

Exit codes: 0 ok, 1 render/verification failed, 2 usage or environment error.
"""
import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cues as CUES  # noqa: E402  (the storyboard cue table a scene page gets)
import media as MEDIA  # noqa: E402  (ffmpeg/ffprobe: SwarmAI's media tools, core.media_tools)

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_FILES = [os.path.join(SKILL_DIR, "runtime", f) for f in ("gsap.min.js", "scene-runtime.js")]
SKILL_SERVED = ("runtime", "references", "templates", "assets")   # sub-dirs of the skill a page may load
RENDER_VERSION = "mv-render-1"
OPTIONAL_FILES = ("/project/scenes/shared.css",)   # may be linked by every scene but need not exist
FADE_S = 0.4
JPEG_Q = 92
READY_TIMEOUT_MS = 20000


class UsageError(Exception):
    """bad arguments, missing project files or missing tools -> exit 2"""


class RenderError(Exception):
    """a scene failed to render or verify -> exit 1"""


class CueTableError(UsageError):
    """one scene's storyboard cues cannot be handed to its page (stale cue table, or a cue tts.py would refuse):
    that scene fails, never the scenes around it"""


def tool(name):
    """ffmpeg or ffprobe from SwarmAI's media tools (media.py: pinned, installed on first use); UsageError with one line
    when they cannot be had"""
    try:
        return MEDIA.tool(name)
    except MEDIA.MediaToolsError as e:
        raise UsageError(str(e)) from None


# ---------------------------------------------------------------- storyboard and scene data

def load_storyboard(project):
    p = os.path.join(project, "storyboard.json")
    if not os.path.isfile(p):
        raise UsageError(f"no storyboard.json in {project}")
    try:
        sb = json.load(open(p, encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise UsageError(f"storyboard.json is not valid JSON: {e}")
    for k in ("width", "height", "fps"):
        if not isinstance(sb.get(k), (int, float)) or sb[k] <= 0:
            raise UsageError(f"storyboard.json: '{k}' must be a positive number")
    if not isinstance(sb.get("scenes"), list) or not sb["scenes"]:
        raise UsageError("storyboard.json: 'scenes' must be a non-empty list")
    for s in sb["scenes"]:
        if not isinstance(s, dict) or not re.fullmatch(r"S\d{2,}", str(s.get("id", ""))):
            raise UsageError(f"storyboard.json: bad scene id {s.get('id') if isinstance(s, dict) else s!r}")
    return sb


def scene_frames(sb, sc):
    d = sc.get("duration")
    if not isinstance(d, (int, float)) or d <= 0:
        raise UsageError(f"{sc['id']}: duration is not set (run tts.py, or set it by hand for scenes without narration)")
    return max(1, int(round(float(d) * sb["fps"])))


def read_json_list(path):
    if not os.path.isfile(path):
        return None
    try:
        v = json.load(open(path, encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise UsageError(f"{path}: invalid JSON: {e}")
    if isinstance(v, dict):   # tolerate {"words": [...]} / {"captions": [...]}
        v = v.get("words") or v.get("captions") or []
    return [x for x in v if isinstance(x, dict) and "text" in x and "start" in x]


PUNCT = set("，。！？；：、,.!?;:…")


def captions_from_words(words, limit):
    """fallback when captions.json is missing: break at punctuation or `limit` chars; a line lasts until the next starts"""
    lines, cur, start = [], "", None
    for w in words:
        t = str(w["text"])
        if start is None:
            start = float(w["start"])
        joiner = "" if (not cur or re.match(r"[　-鿿]", t[:1]) or re.search(r"[　-鿿]$", cur)) else " "
        if cur and len((cur + joiner + t).replace(" ", "")) > limit:
            lines.append({"text": cur.strip(), "start": start})
            cur, start, joiner = "", float(w["start"]), ""
        cur += joiner + t
        if t and t[-1] in PUNCT:
            lines.append({"text": cur.strip(), "start": start})
            cur, start = "", None
    if cur.strip():
        lines.append({"text": cur.strip(), "start": start})
    for i, ln in enumerate(lines):
        ln["end"] = lines[i + 1]["start"] if i + 1 < len(lines) else None
    return lines


def scene_data(project, sb, idx, warn=print):
    sc = sb["scenes"][idx]
    sid = sc["id"]
    n = scene_frames(sb, sc)
    vdir = os.path.join(project, "audio", "voice")
    words = read_json_list(os.path.join(vdir, f"{sid}.words.json")) or []
    caps = read_json_list(os.path.join(vdir, f"{sid}.captions.json"))
    show = sb.get("captions", True) is not False
    if caps is None:
        caps = []
        if words and show:
            portrait = sb["height"] > sb["width"]
            caps = captions_from_words(words, 12 if portrait else 16)
            warn(f"  {sid}: no audio/voice/{sid}.captions.json; caption lines derived from words.json")
    style = sb.get("caption_style") if isinstance(sb.get("caption_style"), dict) else {}
    data = {
        "id": sid, "index": idx, "count": len(sb["scenes"]),
        "width": int(sb["width"]), "height": int(sb["height"]), "fps": sb["fps"],
        "duration": n / sb["fps"], "frames": n,
        "words": words, "captions": caps, "showCaptions": show,
        "narration": sc.get("narration") or "", "lang": sb.get("lang") or "", "style": sb.get("style") or "",
        "captionStyle": {k: style.get(k) for k in ("bg", "fg", "font", "size", "radius", "bottom") if style.get(k) is not None},
    }
    # storyboard cues (scripts/cues.py): MV.cue(id) looks the id up in this table. Only a scene that declares cues
    # gets the keys, so a scene without them keeps its data, its fingerprint and MV.cue's keyword search.
    table, estimated, problem = CUES.load_table(project, sc, lambda: CUES.SPEECH.model_of(sb))   # before voicing:
    # the cue times are estimated with the film voice's measured rate (scripts/speech.py)
    if problem:
        raise CueTableError(problem)
    if table is not None:
        data["cues"] = table
        if estimated:
            data["cuesEstimated"] = True
    return data


def caption_at(caps, t):
    cur = None
    for c in caps:
        if float(c["start"]) <= t + 1e-6:
            cur = c
    return cur["text"] if cur else ""


def fade_frames(fps):
    """frames in one fade: the tail clip's length and the frame of the keyframe every scene encode carries"""
    return max(1, int(round(FADE_S * fps)))


def tail_spec(sb, idx, data_next):
    """(frames, [caption text per tail frame]) when this scene fades into the next one, else None"""
    sc = sb["scenes"][idx]
    if sc.get("transition") != "fade" or idx + 1 >= len(sb["scenes"]):
        return None
    k = fade_frames(sb["fps"])
    if data_next and data_next["showCaptions"]:
        caps = [caption_at(data_next["captions"], j / sb["fps"]) for j in range(k)]
    else:
        caps = None
    return k, caps


# ---------------------------------------------------------------- local server (/skill/ and /project/ only)

def make_handler(roots):
    class Handler(BaseHTTPRequestHandler):
        TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
                 ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".woff2": "font/woff2", ".woff": "font/woff",
                 ".ttf": "font/ttf", ".otf": "font/otf", ".mp4": "video/mp4", ".webm": "video/webm"}

        def log_message(self, *a):
            pass

        def _send(self, body_ok):
            full, code = resolve_url(roots, self.path)
            if code != 200:
                self.send_error(code)
                return
            data = open(full, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", self.TYPES.get(os.path.splitext(full)[1].lower(), "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body_ok:
                self.wfile.write(data)

        def do_GET(self):
            self._send(True)

        def do_HEAD(self):
            self._send(False)

        def do_POST(self):
            self.send_error(405)

    return Handler


def resolve_url(roots, url_path):
    """URL path -> (file, 200) or (None, 403/404). Roots: {"skill": (dir, allowed subdirs or None), "project": (dir, None)}"""
    p = unquote(urlsplit(url_path).path)
    parts = p.lstrip("/").split("/", 1)
    if len(parts) < 2 or parts[0] not in roots or "\x00" in p:
        return None, 404
    root, allowed = roots[parts[0]]
    rel = parts[1]
    segs = rel.replace("\\", "/").split("/")
    if any(s in ("..", ".") for s in segs) or rel.startswith("/") or any(s.startswith(".") for s in segs if s):
        return None, 403
    if allowed is not None and segs[0] not in allowed:
        return None, 403
    root_real = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root_real, *segs))
    if os.path.commonpath([full, root_real]) != root_real:
        return None, 403
    if not os.path.isfile(full):
        return None, 404
    return full, 200


class Server:
    def __init__(self, project):
        self.roots = {"skill": (SKILL_DIR, SKILL_SERVED), "project": (os.path.abspath(project), None)}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.roots))
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


# ---------------------------------------------------------------- fingerprint

REF_RX = re.compile(r"""(?:href|src)\s*=\s*["']([^"'#?]+)|url\(\s*["']?([^"')#?]+)|@import\s+["']([^"']+)""")


def referenced_files(roots, text, base_url):
    out = []
    for m in REF_RX.finditer(text):
        ref = next(g for g in m.groups() if g)
        if ref.startswith(("data:", "#")):
            continue
        if ref.startswith("/"):
            url = ref
        else:   # relative to the page or css URL
            url = os.path.normpath(os.path.join(os.path.dirname(base_url), ref)).replace("\\", "/")
        full, code = resolve_url(roots, url)
        out.append((url, full))
    return out


def fingerprint(project, roots, data, tail):
    h = hashlib.sha256()
    h.update(RENDER_VERSION.encode())
    html_url = f"/project/scenes/{data['id']}.html"
    html_path = os.path.join(project, "scenes", f"{data['id']}.html")
    html = open(html_path, "rb").read()
    h.update(html)
    seen = set()
    files = [(u, f) for u, f in referenced_files(roots, html.decode("utf-8", "replace"), html_url)]
    files += [("/skill/runtime/" + os.path.basename(f), f) for f in RUNTIME_FILES]
    files.append(("/project/scenes/shared.css", os.path.join(project, "scenes", "shared.css")))
    i = 0
    while i < len(files):
        url, f = files[i]
        i += 1
        if url in seen:
            continue
        seen.add(url)
        h.update(url.encode())
        if f and os.path.isfile(f):
            b = open(f, "rb").read()
            h.update(hashlib.sha256(b).digest())
            if f.endswith(".css") and len(seen) < 200:
                files += referenced_files(roots, b.decode("utf-8", "replace"), url)
        else:
            h.update(b"<missing>")
    # scene position (index/count) is excluded so inserting a scene does not re-render the others
    h.update(json.dumps({k: v for k, v in data.items() if k not in ("index", "count")}, sort_keys=True, ensure_ascii=False).encode())
    h.update(json.dumps(tail, ensure_ascii=False).encode())
    return h.hexdigest()


# ---------------------------------------------------------------- browser

LAUNCH_ARGS = ["--force-color-profile=srgb", "--hide-scrollbars", "--mute-audio", "--disable-background-timer-throttling",
               "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
               "--proxy-server=http://127.0.0.1:9", "--no-first-run", "--disable-extensions"]

# Text rectangles of visible author text that intrude into the caption band / leave the safe box (used by check.py).
# Measured with the camera at rest: #camera's transform (the film layer's shot-long push, a scene's own camera move)
# is a whole-frame move, not a layout, so it is set to none for the measurement and put back exactly as it was
# before returning (the probe runs after the still is taken and never during a video render).
PROBE_JS = r"""() => {
  const W = innerWidth, H = innerHeight, top = MV.captionTop, sx = MV.safe.x, sy = MV.safe.y;
  const band = [], outside = [];
  const cam = document.getElementById('camera'), camWas = cam ? cam.style.transform : null;
  if (cam) cam.style.transform = 'none';
  try {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode())) {
      const txt = n.textContent.trim();
      if (!txt) continue;
      const el = n.parentElement;
      if (!el || el.closest('#mv-caption') || el.closest('script,style')) continue;
      let op = 1, e = el, hidden = false;
      while (e) { const cs = getComputedStyle(e);
        if (cs.display === 'none' || cs.visibility === 'hidden') { hidden = true; break; }
        op *= parseFloat(cs.opacity); e = e.parentElement; }
      if (hidden || op < 0.05) continue;
      const r = document.createRange(); r.selectNodeContents(n);
      for (const b of r.getClientRects()) {
        if (b.width < 1 || b.height < 1 || b.right <= 0 || b.left >= W || b.bottom <= 0 || b.top >= H) continue;
        const item = {text: txt.slice(0, 40), left: Math.round(b.left), top: Math.round(b.top), right: Math.round(b.right), bottom: Math.round(b.bottom)};
        if (MV.showCaptions && b.bottom > top + 1) band.push(item);
        else if (b.left < sx - 1 || b.right > W - sx + 1 || b.top < sy - 1 || b.bottom > H - sy + 1) outside.push(item);
        break;
      }
    }
  } finally {
    if (cam) cam.style.transform = camWas;
  }
  return {band, outside, captionTop: top, cameraAtRest: !!cam};
}"""


DRIVER = os.path.join(SKILL_DIR, "scripts", "render_driver.mjs")
START_HANG_S = 120       # the driver must report Chromium running within this (a launch takes seconds)
REQUEST_HANG_S = 300     # one request (open, a frame, an evaluate) longer than this is a hang, never a slow page
STREAM_LIMIT = 1 << 26   # longest JSON header line the driver may send (a large __mvTweens() list)

# What the driver's Node and Chromium get from the caller's environment: what they need to run and lay out text
# (paths, temp, locale, time zone, fonts, libraries); nothing else, so no credential and no variable that changes how
# Node or Playwright behave (NODE_OPTIONS, ...) reaches a process that runs scene pages.
DRIVER_ENV = (
    "PATH", "HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP", "SystemRoot", "windir",
    "LOCALAPPDATA", "APPDATA", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TZ",
    "FONTCONFIG_FILE", "FONTCONFIG_PATH", "LD_LIBRARY_PATH", "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_DATA_DIRS",
)


def one_line(text, limit=600):
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())[:limit]


def runtime_module():
    """core.feature_map.runtime: as SwarmAI's own interpreter has it, else from the backend folder this skill lives
    in (<backend>/skills/s_motion-video/scripts)"""
    try:
        from core.feature_map import runtime
        return runtime
    except ImportError:
        pass
    d = os.path.dirname(os.path.realpath(__file__))
    while os.path.dirname(d) != d:
        if os.path.isfile(os.path.join(d, "core", "feature_map", "runtime.py")):
            sys.path.insert(0, d)
            try:
                from core.feature_map import runtime
                return runtime
            except ImportError:
                break
        d = os.path.dirname(d)
    raise UsageError('the renderer needs SwarmAI\'s pinned browser runtime (core.feature_map.runtime), which cannot '
                     'be imported here; run the script with "$SWARM_BACKEND_BIN" py')


def browser_runtime():
    """the pinned Node + Playwright + Chromium runtime, installed on first use; UsageError with its reason when it
    cannot be had"""
    runtime = runtime_module()
    try:
        if not os.environ.get("SWARM_FEATURE_MAP_RUNTIME") and not (runtime.runtime_dir() / "ready.json").is_file():
            print("render: installing SwarmAI's pinned browser runtime (a one-time download on first use)", file=sys.stderr)
        return runtime.ensure()
    except runtime.RuntimeUnavailable as e:
        raise UsageError(f"the pinned browser runtime is not available: {one_line(e.reason)}") from None
    except (ImportError, OSError) as e:
        raise UsageError(f"the pinned browser runtime is not available: {one_line(e)}") from None


def driver_env(rt):
    """the driver's environment: the allowed caller variables (matched case-insensitively: Windows stores SystemRoot as
    SYSTEMROOT, and Chromium needs it), the runtime's own, and the pinned @playwright/test entry point"""
    allowed = {k.upper() for k in DRIVER_ENV}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(rt.env())
    env["MV_PLAYWRIGHT"] = (rt.playwright_pkg / "index.mjs").resolve().as_uri()
    return env


class DriverError(RenderError):
    """a request the driver answered with an error; carries the page events of that reply"""

    def __init__(self, msg, events=None):
        super().__init__(msg)
        self.events = events


class Browser:
    """One Chromium for a run, driven by render_driver.mjs on the pinned runtime. Requests are id-tagged and may be
    in flight together (one per scene page); a reply is a JSON header line plus its `bytes` raw bytes."""

    def __init__(self, proc, err, version):
        self.proc, self.err, self.version = proc, err, version
        self.pending = {}      # id -> (future, op)
        self.next_id = 0
        self.dead = None       # why the driver is gone, once it is
        self.reader = asyncio.get_running_loop().create_task(self._read())

    @classmethod
    async def start(cls):
        rt = browser_runtime()
        err = tempfile.TemporaryFile()
        cfg = json.dumps({"args": LAUNCH_ARGS, "timeout": 60000})
        from core import process_group   # SwarmAI's py carries it
        try:
            # its own process group: kill() ends the driver with the Chromium it started
            proc = await process_group.exec_async(
                str(rt.node), DRIVER, cfg, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=err,
                env=driver_env(rt), cwd=os.path.dirname(DRIVER), limit=STREAM_LIMIT)
        except OSError as e:
            err.close()
            raise UsageError(f"the pinned Node could not start: {one_line(e)}") from None
        hello = None
        try:
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), START_HANG_S)
                hello = json.loads(line) if line.strip() else None
                if hello is not None and not isinstance(hello, dict):
                    raise ValueError("not an object")
            except asyncio.TimeoutError:
                why = f"Chromium did not start in {START_HANG_S}s"
            except ValueError:
                why = f"the browser driver printed {line[:200]!r}"
            else:
                why = None if hello and hello.get("ready") else ((hello or {}).get("error") or stderr_tail(err)
                                                                  or "the browser driver printed nothing")
        except BaseException:
            # cancelled (or interrupted) while the driver starts: it ends with its Chromium
            await process_group.kill_group_async(proc, grace=0)
            err.close()
            raise
        if why:
            await process_group.kill_group_async(proc, grace=0)
            tail = stderr_tail(err)
            err.close()
            raise UsageError(f"cannot launch the pinned Chromium: {one_line(why, 400)}"
                             + (f" ({tail[:300]})" if tail and tail not in why else ""))
        return cls(proc, err, hello.get("version"))

    async def _read(self):
        why = "the browser driver stopped"
        try:
            while True:
                line = await self.proc.stdout.readline()
                if not line:
                    break
                head = json.loads(line)
                if not isinstance(head, dict):
                    raise ValueError("reply is not a JSON object")
                n = int(head.get("bytes") or 0)
                data = await self.proc.stdout.readexactly(n) if n else b""
                fut = self.pending.pop(head.get("id"), (None, None))[0]
                if fut is not None and not fut.done():
                    fut.set_result((head, data))
        except asyncio.CancelledError:
            why = "the browser driver was closed"
        except Exception as e:   # any broken reply (not JSON, not an object, short): every waiting request fails now
            why = f"the browser driver sent a broken reply ({type(e).__name__})"
        self.dead = why
        for rid, (fut, op) in list(self.pending.items()):
            self.pending.pop(rid, None)
            if not fut.done():
                tail = stderr_tail(self.err)
                fut.set_exception(RenderError(f"{why} during '{op}'" + (f": {tail}" if tail else "")))

    async def request(self, op, **fields):
        """send one request; returns (reply header, bytes). DriverError when the driver answered with an error,
        RenderError when it is gone or does not answer within REQUEST_HANG_S (it is then killed)"""
        if self.dead:
            raise RenderError(f"{self.dead} before '{op}'")
        self.next_id += 1
        rid = self.next_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = (fut, op)
        try:
            self.proc.stdin.write((json.dumps({"id": rid, "op": op, **fields}, ensure_ascii=False) + "\n").encode("utf-8"))
            await self.proc.stdin.drain()
        except (OSError, RuntimeError):
            pass   # the driver is gone: the reader fails the request with its reason
        try:
            head, data = await asyncio.wait_for(fut, REQUEST_HANG_S)
        except asyncio.TimeoutError:
            self.pending.pop(rid, None)
            await self.kill()
            raise RenderError(f"the browser driver did not answer '{op}' in {REQUEST_HANG_S}s (killed)") from None
        if not head.get("ok"):
            raise DriverError(one_line(head.get("error") or f"'{op}' failed", 400), head.get("events"))
        return head, data

    async def kill(self):
        from core import process_group
        await process_group.kill_group_async(self.proc, grace=0)   # the driver and its Chromium

    async def close(self):
        """stdin closed: the driver finishes, closes Chromium and exits; killed if it does not within 30 s"""
        if self.proc.returncode is None:
            try:
                self.proc.stdin.close()
            except (OSError, RuntimeError):
                pass
            try:
                await asyncio.wait_for(self.proc.wait(), 30)
            except asyncio.TimeoutError:
                await self.kill()
        if self.proc.returncode is not None:
            from core import process_group
            await process_group.release_async(self.proc)   # a Chromium the driver left ends too
        try:
            await asyncio.wait_for(self.reader, 10)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            self.reader.cancel()
        self.err.close()


def stderr_tail(err):
    try:
        err.seek(0)
        text = err.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return ""
    return one_line("\n".join(text.strip().splitlines()[-4:]), 400)


class ScenePage:
    """one browser context + page for one scene; collects page errors, failed and blocked requests"""

    def __init__(self, browser, server, data):
        self.browser, self.server, self.data = browser, server, data
        self.errors, self.missing, self.blocked, self.console = [], [], [], []
        self.id = None

    def _take(self, events):
        if events:
            self.errors += events.get("errors") or []
            self.missing += events.get("missing") or []
            self.blocked += events.get("blocked") or []
            self.console += events.get("console") or []

    async def _call(self, op, **fields):
        try:
            head, data = await self.browser.request(op, **fields)
        except DriverError as e:
            self._take(e.events)
            raise RenderError(f"{self.data['id']}: {op}: {e}" + self.problems()) from None
        self._take(head.get("events"))
        return head.get("value"), data

    async def open(self):
        d = self.data
        base = self.server.base + "/"
        url = f"{self.server.base}/project/scenes/{d['id']}.html"
        value, _ = await self._call("open", w=d["width"], h=d["height"], base=base, url=url, timeout=READY_TIMEOUT_MS,
                                    init="window.__MV_DATA = " + json.dumps(d, ensure_ascii=False) + ";")
        self.id = value["page"]
        ready_js = "window.__mvReady === true && !!(window.MV && window.MV.registered)"
        t_end = time.time() + READY_TIMEOUT_MS / 1000
        while not self.errors:
            if await self.evaluate(ready_js):
                break
            if time.time() > t_end:
                state = await self.evaluate("({rt: !!window.MV, reg: !!(window.MV && window.MV.registered)})")
                why = ("the runtime did not load (is /skill/runtime/scene-runtime.js linked?)" if not state["rt"]
                       else "scene did not call MV.register(tl)" if not state["reg"] else "fonts/images never finished loading")
                raise RenderError(f"{d['id']}: page not ready after {READY_TIMEOUT_MS // 1000}s: {why}" + self.problems())
            await asyncio.sleep(0.05)
        if self.errors:
            raise RenderError(f"{d['id']}: page script error" + self.problems())

    def problems(self):
        s = ""
        if self.errors:
            s += "\n    errors: " + " | ".join(self.errors[:5])
        missing = [m for m in self.missing if not m.endswith(OPTIONAL_FILES)]
        if missing:
            s += "\n    missing files: " + ", ".join(missing[:8])
        if self.blocked:
            s += "\n    blocked network requests: " + ", ".join(self.blocked[:5])
        return s

    async def evaluate(self, expr):
        """the value of a JavaScript expression in the page (a promise is awaited)"""
        return (await self._call("eval", page=self.id, expr=expr))[0]

    async def seek(self, t, caption=None):
        await self._call("seek", page=self.id, t=t, caption=caption)

    async def jpeg(self):
        return (await self._call("shot", page=self.id, quality=JPEG_Q))[1]

    async def frame(self, t, caption=None):
        """seek to t (with the caption override when not None), then the JPEG of the frame: one request"""
        return (await self._call("frame", page=self.id, t=t, caption=caption, quality=JPEG_Q))[1]

    async def close(self):
        if self.id is None or self.browser.dead:
            return
        try:
            await self._call("close", page=self.id)
        except RenderError:
            pass
        self.id = None


SETPARAMS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"


def x264_args(fps):
    """the H.264 settings of every encode (scene, tail, fade segment, full re-encode join). A stream-copy join needs the
    same parameter sets in every segment, so they are written once, here."""
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-g", str(int(round(fps * 2))),
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-r", str(fps), "-an"]


def encode_args(fps, out, key_at=None):
    """JPEG (full range, BT.601 matrix) -> H.264 yuv420p limited range, BT.709 matrix and tags.
    key_at: frame index that must start a new GOP (an IDR), so the join can split the scene there without re-encoding"""
    keys = ["-force_key_frames", f"expr:eq(n,{int(key_at)})"] if key_at else []
    return [tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
            "-vf", "scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,"
                   "format=yuv420p," + SETPARAMS] + x264_args(fps) + keys + ["-movflags", "+faststart", out]


async def encode_frames(sp, times, captions, out, key_at=None):
    tmp = out + ".part.mp4"
    from core import process_group
    proc = await process_group.exec_async(*encode_args(sp.data["fps"], tmp, key_at), stdin=asyncio.subprocess.PIPE,
                                          stderr=asyncio.subprocess.PIPE)
    try:
        for i, t in enumerate(times):
            proc.stdin.write(await sp.frame(t, None if captions is None else captions[i]))
            await proc.stdin.drain()
            if sp.errors:
                raise RenderError(f"{sp.data['id']}: page error at t={t:.3f}s" + sp.problems())
        proc.stdin.close()
        err = (await proc.stderr.read()).decode("utf-8", "replace")
        if await proc.wait() != 0:
            raise RenderError(f"{sp.data['id']}: ffmpeg failed: {err[-400:]}")
    except BaseException:
        await process_group.kill_group_async(proc, grace=0)
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    await process_group.release_async(proc)
    os.replace(tmp, out)


async def render_scene_video(browser, server, project, data, tail):
    sid, fps, n = data["id"], data["fps"], data["frames"]
    build = os.path.join(project, "build")
    sp = ScenePage(browser, server, data)
    t0 = time.time()
    try:
        await sp.open()
        t1 = time.time()
        # a keyframe at the fade length in every scene (whatever its neighbours' transitions), so a fade into it is
        # joined by re-encoding only the fade frames and changing a transition never needs a re-render
        k = fade_frames(fps)
        await encode_frames(sp, [i / fps for i in range(n)], None, os.path.join(build, f"{sid}.mp4"), k if n > k else None)
        frames = n
        tail_path = os.path.join(build, f"{sid}.tail.mp4")
        if tail:
            k, caps = tail
            await encode_frames(sp, [(n - 1) / fps] * k, caps, tail_path)
            frames += k
        elif os.path.exists(tail_path):
            os.remove(tail_path)
    finally:
        await sp.close()
    dt = time.time() - t1
    warn = sp.problems()
    return {"id": sid, "frames": frames, "load_s": round(t1 - t0, 2), "capture_s": round(dt, 2),
            "fps": round(frames / dt, 1) if dt > 0 else None, "warnings": warn}


async def preview_scene(browser, server, project, data, probe=True):
    sid, fps, n = data["id"], data["fps"], data["frames"]
    review = os.path.join(project, "review")
    os.makedirs(review, exist_ok=True)
    sp = ScenePage(browser, server, data)
    res = {"id": sid, "stills": [], "errors": [], "missing": [], "blocked": [], "console": [], "tweens": []}
    try:
        await sp.open()
        if probe:
            res["tweens"] = await sp.evaluate("window.__mvTweens ? window.__mvTweens() : []")
        for tag, f in zip("abc", sorted({0, n // 2, n - 1}) if n >= 3 else [0] * 3):
            t = f / fps
            p = os.path.join(review, f"{sid}-{tag}.jpg")
            open(p, "wb").write(await sp.frame(t))
            item = {"tag": tag, "frame": f, "t": round(t, 3), "path": p}
            if probe:
                item.update(await sp.evaluate("(" + PROBE_JS + ")()"))
            res["stills"].append(item)
    except RenderError as e:
        res["errors"].append(str(e))
    except Exception as e:   # anything else (a crashed page, a broken reply)
        res["errors"].append(f"{sid}: {type(e).__name__}: {str(e).splitlines()[0][:300]}" + sp.problems())
    finally:
        await sp.close()
    if sp.errors and not res["errors"]:
        res["errors"].append(f"{sid}: page script error" + sp.problems())
    res["missing"], res["blocked"], res["console"] = sp.missing, sp.blocked, sp.console
    return res


async def with_browser(fn):
    """run fn(browser) with one pinned Chromium (render_driver.mjs), closed afterwards"""
    browser = await Browser.start()
    try:
        return await fn(browser)
    finally:
        await browser.close()


def select_scenes(sb, scene):
    ids = [s["id"] for s in sb["scenes"]]
    if scene is None:
        return list(range(len(ids)))
    if scene not in ids:
        raise UsageError(f"scene {scene} is not in storyboard.json (have: {', '.join(ids)})")
    return [ids.index(scene)]


def check_scene_files(project, sb, idxs):
    for i in idxs:
        sid = sb["scenes"][i]["id"]
        if not os.path.isfile(os.path.join(project, "scenes", f"{sid}.html")):
            raise UsageError(f"missing scenes/{sid}.html")


def preview_scenes(project, scene=None, jobs=3, probe=True, log=print):
    """3 stills per scene (scene = None for all, an id, or a list of ids); returns {id: result}. Used by --preview and check.py"""
    project = os.path.abspath(project)
    sb = load_storyboard(project)
    if isinstance(scene, (list, tuple)):
        idxs = [i for x in scene for i in select_scenes(sb, x)]
    else:
        idxs = select_scenes(sb, scene)
    check_scene_files(project, sb, idxs)
    datas, failed = {}, {}
    for i in idxs:
        try:
            datas[i] = scene_data(project, sb, i, warn=log)
        except CueTableError as e:   # that scene's error; the other scenes still get their stills
            sid = sb["scenes"][i]["id"]
            failed[sid] = {"id": sid, "stills": [], "errors": [str(e)], "missing": [], "blocked": [], "console": [],
                           "tweens": []}

    async def run(browser):
        sem = asyncio.Semaphore(max(1, jobs))

        async def one(i):
            async with sem:
                return await preview_scene(browser, server, project, datas[i], probe)
        return await asyncio.gather(*(one(i) for i in datas))

    results = []
    if datas:
        with Server(project) as server:
            results = asyncio.run(with_browser(run))
    out = {r["id"]: r for r in results}
    out.update(failed)
    return {sb["scenes"][i]["id"]: out[sb["scenes"][i]["id"]] for i in idxs}


def render_scenes(project, scene=None, jobs=3, force=False, log=print):
    project = os.path.abspath(project)
    sb = load_storyboard(project)
    idxs = select_scenes(sb, scene)
    check_scene_files(project, sb, idxs)
    build = os.path.join(project, "build")
    os.makedirs(build, exist_ok=True)
    n_sc = len(sb["scenes"])
    all_data = {}

    def data_of(i):
        if i not in all_data:
            all_data[i] = scene_data(project, sb, i, warn=log)
        return all_data[i]

    todo = []
    with Server(project) as server:
        for i in idxs:
            d = data_of(i)
            # the next scene's data only for a fade (its captions run in the tail): a cut never depends on it
            fades = sb["scenes"][i].get("transition") == "fade" and i + 1 < n_sc
            tail = tail_spec(sb, i, data_of(i + 1) if fades else None)
            if sb["scenes"][i].get("transition") == "fade" and i + 1 >= n_sc:
                log(f"  {d['id']}: transition 'fade' on the last scene has nothing to fade into; treated as cut")
            fp = fingerprint(project, server.roots, d, tail)
            fp_path = os.path.join(build, f"{d['id']}.fp")
            outs = [os.path.join(build, f"{d['id']}.mp4")] + ([os.path.join(build, f"{d['id']}.tail.mp4")] if tail else [])
            if not force and all(os.path.isfile(o) for o in outs) and os.path.isfile(fp_path) and open(fp_path).read().strip() == fp:
                log(f"{d['id']}: up to date (fingerprint match), skipped")
                continue
            todo.append((i, d, tail, fp, fp_path))
        if not todo:
            return []

        async def run(browser):
            sem = asyncio.Semaphore(max(1, jobs))

            async def one(item):
                i, d, tail, fp, fp_path = item
                async with sem:
                    if os.path.exists(fp_path):
                        os.remove(fp_path)
                    r = await render_scene_video(browser, server, project, d, tail)
                    open(fp_path, "w").write(fp + "\n")
                    log(f"{r['id']}: {r['frames']} frames, load {r['load_s']}s, capture+encode {r['capture_s']}s ({r['fps']} frames/s)"
                        + (f"\n  warnings:{r['warnings']}" if r["warnings"] else ""))
                    return r
            return await asyncio.gather(*(one(x) for x in todo))

        t0 = time.time()
        res = asyncio.run(with_browser(run))
        total = sum(r["frames"] for r in res)
        dt = time.time() - t0
        log(f"rendered {len(res)} scene(s), {total} frames in {dt:.1f}s ({total / dt:.1f} frames/s overall, jobs={jobs})")
        return res


# ---------------------------------------------------------------- join and final mux

def probe_frames(path):
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
                        "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        raise RenderError(f"cannot read frame count of {path}: {r.stderr[-200:]}")


def probe_duration(path):
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        raise RenderError(f"cannot read duration of {path}: {r.stderr[-200:]}")


# Every join input chain: setpts alone marks the link variable-rate (ffmpeg 7), and xfade refuses that; the frames are
# already on the 1/fps grid, so fps=<fps> passes each one through unchanged and only restores the constant rate.
JOIN_CHAIN = "setpts=PTS-STARTPTS,fps={fps},format=yuv420p,settb=AVTB"
# what must be identical in every stream-copied segment (the concat demuxer keeps the first file's parameter sets)
STREAM_KEYS = ("codec_name", "profile", "level", "pix_fmt", "width", "height", "sample_aspect_ratio", "color_range",
               "color_space", "color_transfer", "color_primaries", "time_base", "r_frame_rate", "extradata_hash")


def probe_stream(path):
    """the codec parameters of the first video stream, STREAM_KEYS only (extradata_hash = the H.264 parameter sets)"""
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_streams", "-show_data_hash", "SHA256",  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
                        "-of", "json", path], capture_output=True, text=True)
    try:
        st = json.loads(r.stdout)["streams"][0]
    except (ValueError, KeyError, IndexError):
        raise RenderError(f"cannot read the video stream of {path}: {r.stderr[-200:]}")
    return {k: st.get(k) for k in STREAM_KEYS}


def probe_packets(path):
    """(time_base as Fraction, [(pts, dts, is_key)] in decode order) of the first video stream"""
    r = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
                        "stream=time_base:packet=pts,dts,flags", "-of", "json", path], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        tb = Fraction(d["streams"][0]["time_base"])
        pk = [(int(p["pts"]), int(p["dts"]), "K" in p.get("flags", "")) for p in d.get("packets", [])]
    except (ValueError, KeyError, IndexError, TypeError):
        raise RenderError(f"cannot read the packets of {path}: {r.stderr[-200:]}")
    return tb, pk


def keyframe_times(path, fps):
    """{frame index: exact presentation time (Fraction, seconds)} of the keyframes (IDR) of a scene encode"""
    tb, pk = probe_packets(path)
    rate = Fraction(str(fps))
    return {int(round(pts * tb * rate)): pts * tb for pts, _, key in pk if key}


def plan_split(ids, frames, fades, keyframes, k):
    """Segments of a stream-copy join, or (None, reason) when it cannot be done.
    frames[i]: frames of scene i; fades[i]: scene i fades into scene i+1; keyframes[i]: keyframe frame indices of scene i;
    k: frames in a fade. Returns ([segment], [(scene index, head frames)] for fades that run past k), where a segment is
    {"kind": "copy", "scene": i, "start": first frame, "frames": count} (stream copy of scene i from a keyframe) or
    {"kind": "fade", "scene": i, "head": h}: tail of scene i cross-faded into the first k frames of scene i+1, then
    frames k..h-1 of scene i+1, all encoded; h = the first keyframe of scene i+1 at or after k (its frame count if none)."""
    segs, longer, start = [], [], 0
    for i, n in enumerate(frames):
        if start < n:
            segs.append({"kind": "copy", "scene": i, "start": start, "frames": n - start})
        if fades[i]:
            m = frames[i + 1]
            if m <= k:
                return None, (f"{ids[i]} fades into {ids[i + 1]}, which is not longer than the fade "
                              f"({m} frames, the fade is {k})")
            h = min([f for f in keyframes[i + 1] if f >= k] or [m])
            if h > k:
                longer.append((i + 1, h))
            segs.append({"kind": "fade", "scene": i, "head": h})
            start = h
        else:
            start = 0
    return segs, longer


def concat_time(frames, fps):
    """frames / fps as a concat-script time string, rounded to the microsecond"""
    rate = Fraction(str(fps))
    us = int(round(Fraction(frames) * 1000000 / rate))
    return f"{us // 1000000}.{us % 1000000:06d}"


def join_split(build, ids, plan, keyframes, fps, k, out):
    """encode the fade segments (in parallel), then concat everything with stream copy into `out`.
    Returns the stream parameters of each fade segment {name: params}. Work files live in build/join.tmp/ and are removed."""
    work = os.path.join(build, "join.tmp")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    chain = JOIN_CHAIN.format(fps=fps)
    try:
        def encode_fade(seg):
            i, h = seg["scene"], seg["head"]
            dst = os.path.join(work, f"{ids[i]}.fade.mp4")
            graph = (f"[0:v]{chain}[a];[1:v]trim=end_frame={h},{chain}[b];"
                     f"[a][b]xfade=transition=fade:duration={k / fps:.6f}:offset=0,{SETPARAMS}[out]")
            cmd = [tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
                   "-i", os.path.join(build, f"{ids[i]}.tail.mp4"), "-i", os.path.join(build, f"{ids[i + 1]}.mp4"),
                   "-filter_complex", graph, "-map", "[out]", "-frames:v", str(h)] + x264_args(fps) + ["-movflags", "+faststart", dst]
            r = subprocess.run(cmd, capture_output=True, text=True)  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
            if r.returncode != 0:
                raise RenderError(f"fade {ids[i]} -> {ids[i + 1]}: ffmpeg failed: {r.stderr[-400:]}")
            got = probe_frames(dst)
            if got != h:
                raise RenderError(f"fade {ids[i]} -> {ids[i + 1]}: {got} frames encoded, expected {h}")
            return dst

        fades = [seg for seg in plan if seg["kind"] == "fade"]
        params = {}
        if fades:
            with ThreadPoolExecutor(max_workers=min(4, len(fades))) as ex:
                for seg, dst in zip(fades, ex.map(encode_fade, fades)):
                    params[os.path.basename(dst)] = probe_stream(dst)
        lines = []
        for seg in plan:
            i = seg["scene"]
            if seg["kind"] == "copy":
                lines.append(f"file '../{ids[i]}.mp4'")
                if seg["start"]:
                    # the keyframe's own time (to the microsecond; the demuxer converts it back to the nearest stream
                    # tick and seeks to the keyframe at or before it, so the scene enters exactly at that keyframe)
                    us = int(round(keyframes[i][seg["start"]] * 1000000))
                    lines.append(f"inpoint {us // 1000000}.{us % 1000000:06d}")
                lines.append(f"duration {concat_time(seg['frames'], fps)}")
            else:
                lines.append(f"file '{ids[i]}.fade.mp4'")
                lines.append(f"duration {concat_time(seg['head'], fps)}")
        lst = os.path.join(work, "concat.txt")
        with open(lst, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        cmd = [tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
               "-map", "0:v:0", "-c:v", "copy", "-an", "-movflags", "+faststart", out]
        r = subprocess.run(cmd, capture_output=True, text=True)  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
        if r.returncode != 0:
            raise RenderError(f"concat (stream copy) failed: {r.stderr[-400:]}")
        return params
    finally:
        shutil.rmtree(work, ignore_errors=True)


def verify_picture(path, total, fps, ref):
    """None when `path` is a sound join of `total` frames, else what is wrong: codec parameters equal `ref`, frame count,
    every frame on the 1/fps grid from 0 with no gap or duplicate, strictly increasing decode timestamps, the duration,
    and one full decode without an error"""
    got = probe_stream(path)
    if got != ref:
        return "codec parameters differ from the scenes': " + ", ".join(k for k in STREAM_KEYS if got.get(k) != ref.get(k))
    tb, pk = probe_packets(path)
    if len(pk) != total:
        return f"{len(pk)} frames, the storyboard sum is {total}"
    for j in range(1, len(pk)):
        if pk[j][1] <= pk[j - 1][1]:
            return f"decode timestamps not increasing at packet {j}"
    rate = Fraction(str(fps))
    if sorted(int(round(p[0] * tb * rate)) for p in pk) != list(range(total)):
        return "frame timestamps are not one per 1/fps step from 0"
    dur = probe_duration(path)
    if abs(dur - total / fps) > 0.5 / fps:
        return f"duration {dur:.3f}s, expected {total / fps:.3f}s"
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", path, "-map", "0:v:0", "-f", "null", "-"], capture_output=True, text=True)  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
    if r.returncode != 0 or r.stderr.strip():
        return "decode errors: " + (r.stderr.strip() or f"ffmpeg exit {r.returncode}")[-300:]
    return None


def join_reencode(clips, frames, fps, out):
    """the whole film in one filter graph, every frame re-encoded: cuts concatenated, each fade = xfade of the outgoing
    scene's tail into the first 0.4 s of the next scene at offset = end of the outgoing scene. clips: [(scene, tail or None)]"""
    inputs, graph, labels, k_in = [], [], [], 0
    chain = JOIN_CHAIN.format(fps=fps)
    for p, t in clips:
        inputs += ["-i", p]
        labels.append([f"v{k_in}"])
        graph.append(f"[{k_in}:v]{chain}[v{k_in}]")
        k_in += 1
        if t:
            inputs += ["-i", t]
            labels[-1].append(f"v{k_in}")
            graph.append(f"[{k_in}:v]{chain}[v{k_in}]")
            k_in += 1
    acc, acc_frames, step = labels[0][0], frames[0], 0
    k_fade = fade_frames(fps)
    for i in range(1, len(clips)):
        nxt = labels[i][0]
        prev_tail = labels[i - 1][1] if len(labels[i - 1]) > 1 else None
        step += 1
        if prev_tail:
            graph.append(f"[{acc}][{prev_tail}]concat=n=2:v=1:a=0[t{step}]")
            graph.append(f"[t{step}][{nxt}]xfade=transition=fade:duration={k_fade / fps:.6f}:offset={acc_frames / fps:.6f}[j{step}]")
        else:
            graph.append(f"[{acc}][{nxt}]concat=n=2:v=1:a=0[j{step}]")
        acc, acc_frames = f"j{step}", acc_frames + frames[i]
    graph.append(f"[{acc}]{SETPARAMS}[out]")
    cmd = [tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error"] + inputs + [
        "-filter_complex", ";".join(graph), "-map", "[out]", "-frames:v", str(sum(frames))] + x264_args(fps) + [
        "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True)  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
    if r.returncode != 0:
        if os.path.exists(out):
            os.remove(out)
        raise RenderError(f"join failed: {r.stderr[-600:]}")


def join(project, log=print):
    project = os.path.abspath(project)
    sb = load_storyboard(project)
    fps = sb["fps"]
    build = os.path.join(project, "build")
    scenes = sb["scenes"]
    ids = [s["id"] for s in scenes]
    frames = [scene_frames(sb, s) for s in scenes]
    fades = [s.get("transition") == "fade" and i + 1 < len(scenes) for i, s in enumerate(scenes)]
    k = fade_frames(fps)
    clips = []
    for i, s in enumerate(scenes):
        p = os.path.join(build, f"{s['id']}.mp4")
        if not os.path.isfile(p):
            raise RenderError(f"missing build/{s['id']}.mp4 (render it first)")
        got = probe_frames(p)
        if got != frames[i]:
            raise RenderError(f"build/{s['id']}.mp4 has {got} frames, storyboard says {frames[i]} (re-render with --force)")
        tail = os.path.join(build, f"{s['id']}.tail.mp4") if fades[i] else None
        if fades[i]:
            if not os.path.isfile(tail):
                raise RenderError(f"missing build/{s['id']}.tail.mp4 for the fade into {scenes[i + 1]['id']} (re-render {s['id']})")
            got = probe_frames(tail)
            if got != k:
                raise RenderError(f"build/{s['id']}.tail.mp4 has {got} frames, the fade needs {k} (re-render {s['id']} with --force)")
        clips.append((p, tail))
    out = os.path.join(build, "picture.mp4")
    jfp = hashlib.sha256(json.dumps([RENDER_VERSION, fps, [s.get("transition") for s in scenes],
                                     [open(os.path.join(build, f"{s['id']}.fp")).read() if os.path.isfile(os.path.join(build, f"{s['id']}.fp")) else "" for s in scenes],
                                     ]).encode()).hexdigest()
    jfp_path = os.path.join(build, "picture.fp")
    total = sum(frames)
    if os.path.isfile(out) and os.path.isfile(jfp_path) and open(jfp_path).read().strip() == jfp:
        log("picture.mp4: up to date, skipped")
        return out
    t0 = time.time()
    tmp = out + ".part.mp4"
    how, why = None, None
    try:
        ref = probe_stream(clips[0][0])
        for p, _ in clips[1:]:
            got = probe_stream(p)
            if got != ref:
                why = (f"codec parameters of build/{os.path.basename(p)} differ from build/{os.path.basename(clips[0][0])} ("
                       + ", ".join(x for x in STREAM_KEYS if got.get(x) != ref.get(x)) + "); re-render with --force to match")
                break
        if why is None:
            keyframes = [keyframe_times(clips[i][0], fps) if i and fades[i - 1] else {} for i in range(len(clips))]
            plan, longer = plan_split(ids, frames, fades, [sorted(kf) for kf in keyframes], k)
            if plan is None:
                why = longer
            else:
                for i, h in longer:
                    log(f"  {ids[i]}: no keyframe at frame {k} (encoded before keyframe-split joins); its fade re-encodes "
                        f"frames 0-{h - 1}; re-render {ids[i]} with --force for a lossless split")
                seg_params = join_split(build, ids, plan, keyframes, fps, k, tmp)
                bad = [n for n, prm in seg_params.items() if prm != ref]
                if bad:
                    why = (f"the fade segment {bad[0]} was encoded with different codec parameters than the scenes ("
                           + ", ".join(x for x in STREAM_KEYS if seg_params[bad[0]].get(x) != ref.get(x)) + ")")
                else:
                    problem = verify_picture(tmp, total, fps, ref)
                    if problem:
                        why = f"the stream-copy join failed its check: {problem}"
                    else:
                        n_fade = sum(seg["head"] for seg in plan if seg["kind"] == "fade")
                        how = (f"concat + per-fade encode (stream copy, {n_fade} fade frames encoded)" if n_fade
                               else "concat (stream copy)")
    except RenderError as e:
        why = f"the stream-copy join failed: {e}"
    if how is None:
        if os.path.exists(tmp):
            os.remove(tmp)
        log(f"picture.mp4: joining by full re-encode: {why}")
        join_reencode(clips, frames, fps, tmp)
        how = "concat + xfade (full re-encode)"
    got = probe_frames(tmp)
    if got != total:
        os.remove(tmp)
        raise RenderError(f"joined picture has {got} frames, storyboard sum is {total}")
    os.replace(tmp, out)
    open(jfp_path, "w").write(jfp + "\n")
    log(f"picture.mp4: {total} frames ({total / fps:.2f}s) via {how} in {time.time() - t0:.1f}s")
    return out


def slug_of(project, sb):
    s = sb.get("slug") or re.sub(r"^\d{4}-\d{2}-\d{2}-", "", os.path.basename(os.path.abspath(project).rstrip("/")))
    s = re.sub(r"[^\w\-]+", "-", s).strip("-")
    return s or "film"


def final(project, log=print):
    project = os.path.abspath(project)
    sb = load_storyboard(project)
    fps = sb["fps"]
    pic = os.path.join(project, "build", "picture.mp4")
    mix = os.path.join(project, "build", "mix.wav")
    for p in (pic, mix):
        if not os.path.isfile(p):
            raise RenderError(f"missing {os.path.relpath(p, project)}" + (" (run mix.py)" if p == mix else " (run --join)"))
    v = probe_frames(pic) / fps
    a = probe_duration(mix)
    if abs(v - a) > 1.0 / fps + 1e-6:
        raise RenderError(f"audio and picture lengths differ: picture {v:.3f}s, mix.wav {a:.3f}s (more than 1 frame); "
                          "re-run mix.py after changing durations")
    out_dir = os.path.join(project, "out")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, slug_of(project, sb) + ".mp4")
    tmp = out + ".part.mp4"
    r = subprocess.run([tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", pic, "-i", mix, "-map", "0:v:0", "-map", "1:a:0",  # lifetime: ffmpeg/ffprobe on a local file, bounded by the file; starts no children
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", tmp],
                       capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RenderError(f"final mux failed: {r.stderr[-400:]}")
    os.replace(tmp, out)
    log(f"final: {out} (picture {v:.3f}s, audio {a:.3f}s)")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Render scene pages to MP4 (frame-exact seek render).")
    ap.add_argument("--project", required=True, help="project directory")
    ap.add_argument("--scene", help="render one scene, e.g. S03")
    ap.add_argument("--preview", action="store_true", help="only 3 stills per scene into review/<id>-{a,b,c}.jpg")
    ap.add_argument("--jobs", type=int, default=3, help="scenes rendered in parallel (default 3)")
    ap.add_argument("--join", action="store_true", help="join all scenes into build/picture.mp4")
    ap.add_argument("--final", action="store_true", help="join, then mux build/mix.wav into out/<slug>.mp4")
    ap.add_argument("--force", action="store_true", help="re-render even if the fingerprint matches")
    a = ap.parse_args(argv)
    try:
        if not os.path.isdir(a.project):
            raise UsageError(f"project directory not found: {a.project}")
        if a.jobs < 1:
            raise UsageError("--jobs must be >= 1")
        if a.preview:
            if a.join or a.final:
                raise UsageError("--preview cannot be combined with --join/--final")
            res = preview_scenes(a.project, a.scene, a.jobs, probe=False)
            bad = 0
            for sid, r in res.items():
                if r["errors"]:
                    bad += 1
                    print(f"{sid}: FAILED\n  " + "\n  ".join(r["errors"]))
                else:
                    print(f"{sid}: " + ", ".join(os.path.relpath(s["path"], a.project) for s in r["stills"]))
                for m in r["missing"]:
                    if not m.endswith(OPTIONAL_FILES):
                        print(f"  warning: {m}")
            return 1 if bad else 0
        if (a.join or a.final) and a.scene:
            raise UsageError("--join/--final work on the whole film; drop --scene")
        render_scenes(a.project, a.scene, a.jobs, a.force)
        if a.join or a.final:
            join(a.project)
        if a.final:
            final(a.project)
        return 0
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except RenderError as e:
        print(f"render failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
