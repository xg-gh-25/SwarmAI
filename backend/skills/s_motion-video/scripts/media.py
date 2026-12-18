"""media.py: ffmpeg and ffprobe for the motion-video scripts, from SwarmAI's one resolver (core.media_tools).

SwarmAI installs pinned ffmpeg/ffprobe builds on first use (one download), so the person never installs them.
The scripts stay standard-library only: this module runs the resolver's CLI (`python -m core.media_tools --json`)
once per process and caches its answer. Which backend answers: SwarmAI's packaged backend program when this script
runs inside it; else the backend on this interpreter's import path (what `"$SWARM_BACKEND_BIN" py` puts there); else
`$SWARM_BACKEND_BIN py -m ...` (set but naming no file: unavailable, never a fallback); only when $SWARM_BACKEND_BIN is
not set (a source checkout run without SwarmAI, e.g. CI), the backend this skill ships in
(<backend>/skills/<skill>/scripts, never under a .claude folder). A folder counts as a backend only when it holds
desktop_main.py and core/media_tools.py; no other folder is searched, so a core/media_tools.py planted in the
workspace is never run.

tool(name) returns the path; when the tools cannot be had it raises MediaToolsError with one line that says SwarmAI
installs them on first use and why it could not (each script turns that into its own exit 2). The resolver prints its
one-time download notice on stderr, which this module passes through.
"""
import json
import os
import subprocess
import sys

TOOLS = ("ffmpeg", "ffprobe")
RESOLVE_TIMEOUT_S = 2700      # the resolver may wait for another install (up to 1320 s) and then run its own (1200 s)
_CACHE = {}


class MediaToolsError(Exception):
    """ffmpeg/ffprobe cannot be had here; str() is one line"""


def _is_backend(d):
    return bool(d) and all(os.path.isfile(os.path.join(d, *p)) for p in (("desktop_main.py",), ("core", "media_tools.py")))


def _imported_backend():
    """the SwarmAI backend on this interpreter's import path (the `py` runner puts it right after the script's own
    folder), or None. The first entry is never taken: it is the script's folder, or the working directory under
    `python -m`, and neither vouches for a backend."""
    for d in sys.path[1:]:
        if _is_backend(d):
            return os.path.realpath(d)
    return None


def _shipped_backend():
    """the backend this skill ships in (<backend>/skills/<skill>/scripts), or None; never a folder named .claude
    or inside one (where the workspace keeps its deployed copies of the skills)"""
    skills = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    backend = os.path.dirname(skills)
    if os.path.basename(skills) != "skills" or ".claude" in backend.split(os.sep) or not _is_backend(backend):
        return None
    return backend


def _resolver_command():
    """(argv, cwd) of the resolver CLI, or None. In order: SwarmAI's packaged backend program; the backend on this
    interpreter's import path; $SWARM_BACKEND_BIN (set but naming no file: None, never a fallback); only when
    $SWARM_BACKEND_BIN is not set, the backend this skill ships in. No other folder is searched, so a
    core/media_tools.py planted in the workspace is never run."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "py", "-m", "core.media_tools"], None
    backend = _imported_backend()
    if backend:
        return [sys.executable, "-m", "core.media_tools"], backend
    bin_ = os.environ.get("SWARM_BACKEND_BIN")
    if bin_:
        return ([bin_, "py", "-m", "core.media_tools"], None) if os.path.isfile(bin_) else None
    backend = _shipped_backend()
    return ([sys.executable, "-m", "core.media_tools"], backend) if backend else None


def resolver_command():
    """(argv, cwd) of the resolver CLI, or None when this script cannot reach SwarmAI's backend"""
    return _resolver_command()


def _one_line(text, limit=500):
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())[:limit]


def tools(install=True):
    """the resolver's result: {"ffmpeg", "ffprobe", "source", "version", ...}; MediaToolsError when unavailable"""
    key = bool(install)
    if key in _CACHE:
        return _CACHE[key]
    cmd = resolver_command()
    if cmd is None:
        raise MediaToolsError("ffmpeg/ffprobe come from SwarmAI's media tools (installed on first use), which cannot be "
                              'reached from here; run the script with "$SWARM_BACKEND_BIN" py')
    argv, cwd = cmd
    argv = argv + ["--json"] + ([] if install else ["--no-install"])
    try:
        from core import process_group   # SwarmAI's py carries it
        r = process_group.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=None, text=True, timeout=RESOLVE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise MediaToolsError(f"SwarmAI's media tools resolver did not answer: {_one_line(e)}") from None
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise MediaToolsError(f"SwarmAI's media tools resolver gave no answer (exit {r.returncode})") from None
    if not res.get("ok"):
        raise MediaToolsError("ffmpeg/ffprobe are not available: SwarmAI installs them on first use, and could not: "
                              + _one_line(res.get("reason", "unknown reason")))
    _CACHE[key] = res
    if install:
        _CACHE[False] = res
    return res


def tool(name, install=True):
    """the absolute path of ffmpeg or ffprobe"""
    if name not in TOOLS:
        raise ValueError(f"unknown media tool {name!r}")
    return tools(install)[name]


def available(install=False):
    """None when both tools can be had (without a download unless install), else the one-line reason"""
    try:
        tools(install)
        return None
    except MediaToolsError as e:
        return str(e)
