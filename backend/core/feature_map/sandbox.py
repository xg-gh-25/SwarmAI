"""The product-built environment a replay runs in (design §6.2-§6.3).

The repo's commands do not decide it:

- a fresh temp directory (under the caller's TMPDIR; with a replay user, in the system's
  shared temporary folder, ``replay_user.sandbox_parent``, since TMPDIR may be out of that
  user's reach) with a **copy** of the checkout's tracked and untracked (not ignored) files,
  so a replay never builds in, or writes to, the person's working tree. Dependency folders are installed fresh by the target's ``prepare`` (the
  package managers' cache directories are passed through so it is fast); a link to the
  main checkout's ``node_modules`` is never reused, because an ``npm ci`` through it
  would wipe the person's own folder;
- the environment emptied to a per-OS allowlist, plus the target's ``env``: a ``HOME``
  inside the sandbox, AWS credential and config files pointed at an empty file,
  ``AWS_EC2_METADATA_DISABLED`` set; ``FEATURE_MAP_MAX_TABS`` (``REPLAY_MAX_TABS``), set
  after the target's ``env`` so it is the same in every replay: SwarmAI's backend reports
  it as its tab limit (``core.resource_monitor.replay_max_tabs``) instead of one sized by
  the host's free memory, so a walk sees the same tab limit on every machine (whether a
  session may start still follows the host's real memory); another app ignores it;
- one random person key per sandbox (made when it is entered): a SwarmAI backend refuses
  a write without a caller key, and nothing in a replay can obtain the person's. It is
  ``FEATURE_MAP_PERSON_KEY`` and ``SWARM_CALLER_KEY`` (set after the target's ``env``);
  a ``curl`` argv the sandbox runs (a target's setup line needs no header) gets it from
  the header file ``caller-key.header`` (``curl_with_key``: only when every URL of the
  line is loopback on a port of this sandbox, with no redirect following and no proxy,
  so the key never reaches another host; never on a command line); the replay browser and
  the Playwright request fixture never hold it: they reach loopback through the sandbox's
  proxy (``browser_proxy``, ``core.feature_map.key_proxy``), which adds it to a request
  only when that request's URL passes the same predicate (``sandbox_url``), judged again
  on every redirect hop. The replay's own backend accepts it as the person
  (``core.resource_monitor.replay_person_key``). It opens only that throwaway backend: a
  normal daemon never takes it;
- free ports chosen here, below the OS's ephemeral range (``PORT_RANGE``); a port
  that already answers is refused;
- every service in its own session / process group (a new process group on Windows),
  so cleanup kills the whole group and never the caller's (a capped helper that killed
  its own group once took the agent and the daemon with it); readiness counts only while
  the service's own process is alive;
- each start state from fresh services (``fresh_start``): every running service is
  stopped, the state gets an empty folder ``{state_dir}`` = ``<sandbox>/state/<state>``,
  and the target and the targets it needs are started again on the ports chosen when
  they were prepared (a prepare step may build a port into the app). Prepare runs once
  per target (``prepare``). A target that keeps its data under ``{state_dir}`` starts
  every state from a clean app; what it keeps elsewhere (``HOME``, the checkout) is
  shared by the states;
- **groups** (``group``): replay can run walks, of one start state or of several, in several
  groups at once. Each group is this sandbox seen with its own services on its own ports, its
  own state folder and ``HOME``, so its walks have an app to themselves as they do in a replay
  that runs them one by one; the folder, the prepared checkout, the key and the services
  declared ``shared`` (they keep no state: a server of built files) are the first group's.
  Those are started once, before any start state (``serve``), and stay up while the groups go
  from state to state, until ``end_groups``.
  The browser of every group is given the first group's ports (``browser_env``: a build may
  hold them) and the group's own proxy sends each to the group's service;
- removed after the run unless ``keep``;
- on a machine that needs a boundary (a Hive, a Linux machine where the replay user exists,
  one whose instance metadata service answers), every process it starts runs in a private
  network, process and file view (``core.feature_map.replay_ns``: the process that uses this
  class is then inside it too, ``contained``), or, where namespaces are not to be had, as the
  replay user (``user``, ``core.feature_map.replay_user``),
  whose traffic to the metadata service the host's firewall rejects: the folder is given to
  that user (ACL), each start goes through sudo with a spawn tag, stopping a start stops
  every process with its tag as that user, closing stops every process of that user, and
  the package caches are that user's own, and its PATH holds no folder inside the Hive
  user's home and always the system tool folders (``replay_user.replay_path``). Once a process of that user has run, the
  person's process writes nothing in the folder by a name that process could have set up
  (a link there would turn the write into one anywhere the person can write): what it
  writes there is a new file (``write_new``: a random name, exclusive create, links not
  followed), a log opened once, exclusively, under the ``logs`` folder handle taken before
  the folder was given away; a start state's folder and its fixture are made by the replay
  user itself; ``HOME``, ``TMPDIR`` and the empty AWS file are made before any process runs.
  The proxy variables are not passed then (a proxy is a way around the firewall rule).

What it does not contain: the app's own server-side network calls and the repo's own
files (a repo-local ``.env`` is part of the checkout) — the trust of running the repo's
tests; on a machine with a metadata service, the instance's credentials are out of reach
(the private namespace or the replay user), and in a private namespace the app has no
network at all but its own loopback. The browser is kept off the network by the replay's proxy (``replay``).

Failures raise ``SandboxError`` whose ``reason`` is a not_run reason: ``dependencies
missing``, ``needs <command>``, ``launch failed``, ``not ready``, ``port taken``.
A readiness URL and a base URL must be http(s) to a loopback host (``loopback_url``):
a target file cannot make the person's machine poll another host.

Exports: CALLER_KEY_HEADER, KEY_ENV, MAX_GROUPS, REPLAY_MAX_TABS, Sandbox, SandboxError, allowed_env,
cache_dirs, curl_key_refusal, curl_with_key, header_file, loopback_url, make_env_files,
sandbox_url.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterable, Mapping

from core.feature_map.files import FeatureMap, Service, Target
from core.feature_map.key_proxy import KeyProxy
from core.feature_map import replay_user
from core.feature_map.replay_user import ReplayUser, home_only, replay_path
from core.process_group import NEW_GROUP, kill_group

STEP_TIMEOUT_S = 1200          # a hang guard per prepare/setup command, never a budget
MAX_GROUPS = 6                 # groups of walks at once, the first one included
PORT_CLOSE_S = 10              # how long a stopped service's port may take to close
PREPARE_STATE = ".prepare"     # {state_dir} while preparing: no start state's name ('.')
_PROXY = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")
_POSIX_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "TZ", *_PROXY)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_LOG_TAIL_BYTES = 64 * 1024
_READ_NEW_MAX = 64 * 1024 * 1024     # a Playwright report or listing; more is refused


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A readiness probe never follows a redirect (a service could point it at another host,
    the metadata service included): a 3xx is an answer, so the service is ready."""

    def redirect_request(self, *_args, **_kwargs):
        return None


# loopback only: no proxy from the person's environment, no redirect
_PROBE = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
_WIN_ALLOW = ("SystemRoot", "windir", "COMSPEC", "PATHEXT", "SystemDrive",
              "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS")
# the caches a prepare step reuses, pointed at the person's real cache folders: each
# tool's own default for the platform (the sandbox HOME would otherwise make every
# replay start from a cold cache). Each entry: (macOS, Linux, Windows) relative to the
# real home; "XDG:" = under $XDG_CACHE_HOME when set, "LOCAL:" = under %LOCALAPPDATA%.
_CACHE_VARS = {
    "npm_config_cache": (".npm", ".npm", "LOCAL:npm-cache"),
    "YARN_CACHE_FOLDER": ("Library/Caches/Yarn", "XDG:yarn", "LOCAL:Yarn/Cache"),
    "PIP_CACHE_DIR": ("Library/Caches/pip", "XDG:pip", "LOCAL:pip/Cache"),
    "UV_CACHE_DIR": ("Library/Caches/uv", "XDG:uv", "LOCAL:uv/cache"),
    "GOMODCACHE": ("go/pkg/mod", "go/pkg/mod", "go/pkg/mod"),
}


def cache_dirs(real_home: Path, platform: str | None = None,
               environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """{variable: folder} of the package caches for *platform* (default: this one). A
    variable the person set themselves wins."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    column = 0 if platform == "darwin" else 2 if platform == "win32" else 1
    out = {}
    for var, defaults in _CACHE_VARS.items():
        if environ.get(var):
            out[var] = environ[var]
            continue
        rel = defaults[column]
        if rel.startswith("XDG:"):
            base = Path(environ.get("XDG_CACHE_HOME") or real_home / ".cache")
            out[var] = str(base / rel[4:])
        elif rel.startswith("LOCAL:"):
            base = Path(environ.get("LOCALAPPDATA") or real_home / "AppData" / "Local")
            out[var] = str(base / rel[6:])
        else:
            out[var] = str(real_home / rel)
    return out


# where a tool version manager keeps its settings and the tools it installed: the command
# on PATH is then its own small program, which looks the real one up there. Under the
# sandbox HOME it finds nothing; mise's `npm` then starts itself again without end, and the
# prepare step hangs until its cap. Relative to the real home; "XDG:" as above.
_TOOL_HOMES = {
    "MISE_CONFIG_DIR": "XDG:XDG_CONFIG_HOME:.config:mise",
    "MISE_DATA_DIR": "XDG:XDG_DATA_HOME:.local/share:mise",
    "ASDF_DATA_DIR": ".asdf",
    "PYENV_ROOT": ".pyenv",
    "RBENV_ROOT": ".rbenv",
    "NODENV_ROOT": ".nodenv",
    "VOLTA_HOME": ".volta",
    "RUSTUP_HOME": ".rustup",
}


def tool_homes(real_home: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """{variable: folder} of the version managers the person has (``_TOOL_HOMES``): what
    they set themselves, else the default folder when it exists."""
    environ = os.environ if environ is None else environ
    out = {}
    for var, rel in _TOOL_HOMES.items():
        if rel.startswith("XDG:"):
            _, base_var, base, name = rel.split(":")
            folder = Path(environ.get(base_var) or real_home / base) / name
        else:
            folder = real_home / rel
        if environ.get(var):
            out[var] = environ[var]
        elif folder.is_dir():
            out[var] = str(folder)
    return out


class SandboxError(RuntimeError):
    def __init__(self, reason: str, detail: str = ""):
        self.reason, self.detail = reason, detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


#: The tab limit every replay's own backend reports (``FEATURE_MAP_MAX_TABS``): the
#: ceiling a quiet machine gives (six chat tabs + Swarm Out + the channel slot), kept
#: equal to ``ResourceMonitor._MAX_TABS_CEILING`` (tests/test_replay_tab_limit.py).
REPLAY_MAX_TABS = 8


#: The caller-key header a SwarmAI backend refuses a write without
#: (``core.caller_identity.HEADER``; not imported: this module stays import-light).
CALLER_KEY_HEADER = "X-Swarm-Caller-Key"
_KEY_RE = re.compile(r"[A-Za-z0-9_-]{20,256}")


def header_file(sandbox: Path) -> Path:
    """The file ``curl -H @<file>`` reads the sandbox's caller-key header from."""
    return Path(sandbox) / "caller-key.header"


def make_env_files(sandbox: Path, person_key: str | None = None) -> None:
    """The folders and the files ``allowed_env`` points at: ``home``, ``tmp`` and ``empty``
    in *sandbox*, and with *person_key* the header file (``header_file``:
    ``X-Swarm-Caller-Key: <key>``; mode 0644: the replay user's curl reads it), which
    ``curl_with_key`` hands to the curl lines bound for the sandbox's own services. Made
    once, before any process runs in it (never written again: by then a process of another
    user may have replaced them with links)."""
    (sandbox / "home").mkdir(exist_ok=True)
    (sandbox / "tmp").mkdir(exist_ok=True)
    for n in range(1, MAX_GROUPS):          # each later group's HOME and state folders
        (sandbox / f"group-{n}" / "home").mkdir(parents=True, exist_ok=True)
        (sandbox / f"group-{n}" / "state").mkdir(exist_ok=True)
    fd = os.open(sandbox / "empty", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NOFOLLOW, 0o644)
    os.close(fd)
    if person_key is None:
        return
    if not _KEY_RE.fullmatch(person_key):
        raise ValueError("the person key is not a key")   # never echoed: it may be one
    fd = os.open(header_file(sandbox),
                 os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NOFOLLOW | _BINARY, 0o644)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o644)                       # the umask may have dropped bits
        os.write(fd, f"{CALLER_KEY_HEADER}: {person_key}\n".encode("ascii"))
    finally:
        os.close(fd)


def allowed_env(sandbox: Path, real_home: Path, extra: Mapping[str, str] | None = None,
                *, own_caches: bool = True, person_key: str | None = None) -> dict[str, str]:
    """The services' environment: the allowlist, a sandbox HOME, empty AWS files,
    the real package caches and version managers' folders, then *extra* (the target's own ``env``), then the replay's
    fixed ``FEATURE_MAP_MAX_TABS`` and, with *person_key*, ``FEATURE_MAP_PERSON_KEY`` and
    ``SWARM_CALLER_KEY`` set to it (a target cannot change them). It writes nothing:
    the folders and the empty file are ``make_env_files``'s. *own_caches* False (another
    user, or a private namespace, runs the services): the caches under *real_home* only, never the person's own
    cache variables, and no proxy variables."""
    names = _POSIX_ALLOW + (_WIN_ALLOW if sys.platform == "win32" else ())
    if not own_caches:
        names = tuple(n for n in names if n not in _PROXY)
    env = {k: os.environ[k] for k in names if k in os.environ}
    home, tmp, empty = sandbox / "home", sandbox / "tmp", sandbox / "empty"
    env.update({"HOME": str(home), "USERPROFILE": str(home), "TMPDIR": str(tmp), "TEMP": str(tmp),
                "TMP": str(tmp), "AWS_CONFIG_FILE": str(empty),
                "AWS_SHARED_CREDENTIALS_FILE": str(empty), "AWS_EC2_METADATA_DISABLED": "true",
                "FEATURE_MAP_SANDBOX": str(sandbox), "CI": "1"})
    env.update(cache_dirs(real_home) if own_caches else cache_dirs(real_home, environ={}))
    if own_caches:          # another user cannot read the person's home, nor run their tools
        env.update(tool_homes(real_home))
    env.setdefault("LANG", "C.UTF-8")
    env.update(dict(extra or {}))
    env["FEATURE_MAP_MAX_TABS"] = str(REPLAY_MAX_TABS)
    if person_key is not None:
        # the sandbox's own person key: its SwarmAI backend accepts it as the person
        # (core.resource_monitor.replay_person_key) and a SwarmAI CLI in the sandbox sends
        # it as its caller key. Playwright never gets it (replay._pw drops KEY_ENV): the
        # sandbox's browser proxy adds it to the requests bound for the sandbox's services
        for name in KEY_ENV:
            env[name] = person_key
    return env


_LOOPBACK = {"127.0.0.1", "localhost", "::1"}

#: The environment variables that carry the sandbox's person key (``allowed_env``).
KEY_ENV = ("FEATURE_MAP_PERSON_KEY", "SWARM_CALLER_KEY")

# The curl options a setup line may use and still get the sandbox key. Anything else
# (-L/--location: curl sends a -H header to every redirect target; -x/--proxy: to the
# proxy; -K/--config, --next, --url-query...: a URL or option the sandbox cannot see)
# leaves the line as written, without the key. A line that gets the key also gets -q
# first, so curl reads no config file (a .curlrc under HOME, CURL_HOME or
# XDG_CONFIG_HOME, which the target can write or point at, could turn on `location`).
_CURL_FLAGS = frozenset("sSfivgkNIG")                        # short, no value
_CURL_VALUE = frozenset("XHdowmAFbeuT")                      # short, one value
_CURL_LONG_FLAGS = frozenset({
    "--silent", "--show-error", "--fail", "--fail-with-body", "--fail-early", "--include",
    "--verbose", "--globoff", "--insecure", "--no-buffer", "--head", "--compressed", "--get"})
_CURL_LONG_VALUE = frozenset({
    "--request", "--header", "--data", "--data-raw", "--data-binary", "--data-urlencode",
    "--json", "--output", "--write-out", "--max-time", "--connect-timeout", "--retry",
    "--retry-delay", "--retry-max-time", "--user-agent", "--url", "--form", "--cookie",
    "--referer", "--user", "--upload-file"})


def sandbox_url(url: str, ports: set[int]) -> bool:
    """*url* is http(s) to a loopback host on one of *ports*, named explicitly: the one
    rule for where the sandbox key goes, for a curl setup line (``curl_key_refusal``) and
    for a replay browser request (``Sandbox.browser_proxy``)."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and parts.hostname in _LOOPBACK
                and parts.port is not None and parts.port in ports)
    except ValueError:
        return False


def curl_key_refusal(argv: list[str], ports: set[int]) -> str | None:
    """Why the ``curl`` *argv* does not get the sandbox key: ``""`` when it does (every
    option is one ``_CURL_*`` names, every URL, positional or ``--url``, is the sandbox's
    own, ``sandbox_url``, and the line sends no key of its own); None when *argv* is not
    a curl."""
    if not argv or os.path.basename(argv[0]).lower() not in ("curl", "curl.exe"):
        return None
    urls: list[str] = []
    headers: list[str] = []
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if name in _CURL_LONG_FLAGS and not eq:
                pass
            elif name in _CURL_LONG_VALUE:
                if not eq:
                    i += 1
                    if i >= len(argv):
                        return f"{name} has no value"
                    value = argv[i]
                if name == "--url":
                    urls.append(value)
                elif name == "--header":
                    headers.append(value)
            else:
                return f"the sandbox does not know the option {name}"
        elif arg.startswith("-") and len(arg) > 1:
            j = 1
            while j < len(arg):
                c = arg[j]
                if c in _CURL_FLAGS:
                    j += 1
                    continue
                if c not in _CURL_VALUE:
                    return f"the sandbox does not know the option -{c}"
                value = arg[j + 1:]
                if not value:
                    i += 1
                    if i >= len(argv):
                        return f"-{c} has no value"
                    value = argv[i]
                if c == "H":
                    headers.append(value)
                break
        else:
            urls.append(arg)
        i += 1
    if not urls:
        return "it names no URL"
    elsewhere = [u for u in urls if not sandbox_url(u, ports)]
    if elsewhere:
        return f"{elsewhere[0][:120]} is not one of this sandbox's own services"
    if any(h.split(":", 1)[0].strip().lower() == CALLER_KEY_HEADER.lower() for h in headers):
        return "it sends a caller key of its own"
    return ""


def curl_with_key(argv: list[str], header: Path | str, ports: set[int]) -> list[str]:
    """*argv* with ``-q --noproxy * -H @<header>`` after the program when it is a ``curl``
    that gets the sandbox key (``curl_key_refusal`` is ``""``); otherwise *argv*
    unchanged. ``-q`` must come first: curl then reads no config file. The key stays in
    *header*: the argv names only the file."""
    if curl_key_refusal(argv, ports) != "":
        return argv
    return [argv[0], "-q", "--noproxy", "*", "-H", "@" + str(header), *argv[1:]]


def loopback_url(url: str, what: str) -> str:
    """*url* when it is http(s) to 127.0.0.1, localhost or [::1]; else ``bad file``."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host, parts = None, None
    if parts is None or parts.scheme not in ("http", "https") or host not in _LOOPBACK:
        raise SandboxError("bad file", f"{what} must be http(s) to 127.0.0.1, localhost or "
                           f"[::1], not {url[:120]}")
    return url


# Below every OS's ephemeral range (macOS/Windows 49152+, Linux 32768+). A port the OS
# hands out for bind(0) is free only until any process asks for one: a service that
# opens its own listener on port 0 (the SwarmAI backend does) can take the port chosen
# for the next service. A port from this range is never handed out that way.
PORT_RANGE = (20000, 32000)


def _free_port(taken: Iterable[int] = ()) -> int:
    """A loopback port no one listens on, from ``PORT_RANGE``, not in *taken*."""
    import random
    taken = set(taken)
    for _ in range(200):
        port = random.randrange(*PORT_RANGE)
        if port in taken or _answers(port):
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise SandboxError("port taken", f"no free port in {PORT_RANGE[0]}-{PORT_RANGE[1]}")


def _answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def _copy_checkout(root: Path, dest: Path) -> None:
    """Tracked + untracked (not ignored) files of *root*, symlinks kept as links."""
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard"],  # lifetime: a short local git command; starts no long-lived children
                            capture_output=True, check=True, timeout=300).stdout
    dest.mkdir(parents=True, exist_ok=True)
    for raw in listed.split(b"\0"):
        if not raw:
            continue
        rel = os.fsdecode(raw)
        src, dst = root / rel, dest / rel
        if not src.exists() and not src.is_symlink():
            continue                       # deleted in the working tree
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            try:
                os.symlink(os.readlink(src), dst)
            except OSError:
                shutil.copy2(src, dst, follow_symlinks=True)
        elif src.is_file():
            shutil.copy2(src, dst)


def _kill_group(proc: subprocess.Popen) -> None:
    kill_tag = getattr(proc, "fm_kill", None)
    if kill_tag is not None:
        kill_tag()                         # every process of that start, as the replay user
    kill_group(proc, grace=3)              # the child's own group (new session), never ours


def _kill_groups(procs: list[subprocess.Popen]) -> None:
    """Each of *procs* and its group, at once: each may take its whole grace to end."""
    if procs:
        with ThreadPoolExecutor(max_workers=len(procs)) as pool:
            list(pool.map(_kill_group, procs))


class Sandbox:
    """``with Sandbox(root) as sb: sb.fresh_start(fmap, target, "home");
    sb.setup(fmap, target, "home")``."""

    def __init__(self, root: Path, *, keep: bool = False, real_home: Path | None = None,
                 user: ReplayUser | None = None, contained: bool = False):
        self.root = Path(root)
        self.keep = keep
        self.user = user                        # who its processes run as (None: the person)
        # this process and all it starts are inside a private namespace (replay_ns), its
        # folder taken over with ``adopt``: *real_home* is then the replay's own cache folder
        self.contained = contained
        self.prepare_env: dict[str, str] = {}   # added to the prepare commands' environment only
        self.real_home = Path(user.home if user else (real_home or Path.home()))
        self._spawns = 0
        self.dir: Path | None = None
        self.checkout: Path | None = None
        self.ports: dict[str, int] = {}
        self.procs: list[tuple[str, subprocess.Popen]] = []
        self.serving: dict[str, subprocess.Popen] | None = None  # the shared services (serve)
        self._serve_lock = threading.Lock()     # one group starts one that ended again
        self.prepared: set[str] = set()         # targets whose ports and prepare are done
        self.running: set[str] = set()          # targets whose services are up
        self.state_dir: Path | None = None      # the current start state's folder
        self.logs: dict[str, str] = {}          # service id -> its log's name under logs/
        self.features: Path | None = None       # the sandbox copy of the feature folder
        self.runtime = ""                       # the folder of the runtime the walks run on
        self._logs_fd: int | None = None        # logs/, opened before the folder was given away
        self._log_fds: dict[str, int] = {}      # log name -> its file, opened once
        self.person_key: str | None = None      # one random key per sandbox (__enter__)
        self._proxy: KeyProxy | None = None     # the browser's way to loopback (browser_proxy)
        self.n = 0                              # which group this is (0: the sandbox itself)
        self.first: "Sandbox" = self            # the first group (its ports are the browser's)
        self.groups: list["Sandbox"] = []       # the later groups of the target being replayed
        self._made = 0                          # groups made so far (a log's name is used once)
        self.closing = False                    # nothing starts any more (halt)
        self._tasks: set[subprocess.Popen] = set()  # commands running now, services apart
        self._lock = threading.Lock()           # one per sandbox, for every group: spawn tags, halt

    def __enter__(self) -> "Sandbox":
        # the real path: on macOS the temp folder is reached through /var -> /private/var,
        # and tools that resolve paths (Playwright) would otherwise disagree with ours
        parent = None
        if self.user is not None:
            # the replay user must pass through every folder above the sandbox: the system's
            # shared temporary folder, never the caller's TMPDIR, which may be private
            parent = replay_user.sandbox_parent()
            if parent is None:
                raise replay_user.Unavailable(replay_user.NO_SANDBOX_PARENT)
        # its own name with a replay user: only such a sandbox is swept, under the lock
        # (replay_user.sweep_sandboxes); one the person runs in may be in use outside it
        prefix = "swarm-feature-map-" if parent is None else replay_user.SANDBOX_PREFIX
        self.dir = Path(tempfile.mkdtemp(prefix=prefix,
                                         dir=None if parent is None else str(parent))).resolve()
        self.checkout = self.dir / "checkout"
        _copy_checkout(self.root, self.checkout)
        (self.dir / "logs").mkdir()
        self._open_logs()
        self.state_dir = self.dir / "state" / PREPARE_STATE
        self.state_dir.mkdir(parents=True)
        self.person_key = secrets.token_urlsafe(32)
        make_env_files(self.dir, self.person_key)
        if self.user is not None:
            self.user.grant(self.dir)
        return self

    def adopt(self, folder: Path, person_key: str) -> None:
        """Take over *folder*, a sandbox folder another process made (``__enter__``) and
        nothing has run in yet, with the key it made: the part of a replay inside a private
        namespace (``core.feature_map.replay_inside``), where the person's checkout, which
        ``__enter__`` copies from, does not exist."""
        self.dir = Path(folder)
        self.checkout = self.dir / "checkout"
        self.state_dir = self.dir / "state" / PREPARE_STATE
        self.person_key = person_key
        self._open_logs()

    def _open_logs(self) -> None:
        if os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"):
            self._logs_fd = os.open(self.dir / "logs", os.O_RDONLY | os.O_DIRECTORY)

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self.halt()
        self.stop_user()
        self.close_proxy()
        self.close_logs()
        if self.dir and not self.keep:
            self._remove(self.dir)

    # ---- groups of walks ---------------------------------------------------------------
    def group(self, fmap: FeatureMap, target: Target) -> "Sandbox":
        """Another group of *target*'s walks (made by the first group, after ``prepare``):
        see the module text. Its ports are chosen here, so groups made one after another
        never take each other's; they are this target's, until ``end_groups``."""
        if self.n or len(self.groups) + 1 >= MAX_GROUPS:
            raise ValueError("a group is made by the sandbox itself, up to MAX_GROUPS")
        g = copy.copy(self)
        self._made += 1
        g.n, g.first, g._made = len(self.groups) + 1, self, self._made
        g.groups, g.procs, g.serving, g._tasks = [], [], None, set()
        g.logs, g._log_fds, g.running, g._proxy = {}, {}, set(), None
        taken = {p for s in (self, *self.groups) for p in s.ports.values()}
        g.ports = dict(self.ports)
        for t in self._with_needs(fmap, target):
            for svc in t.services:
                if not svc.shared:
                    g.ports[svc.id] = _free_port(taken)
                    taken.add(g.ports[svc.id])
        g.state_dir = g.home_dir / "state" / PREPARE_STATE
        self.groups.append(g)
        return g

    def end_groups(self) -> None:
        """Stop the groups and the shared services and let them go: the next target's have its
        own ports."""
        for g in self.groups:
            g.stop()
            g.close_proxy()
            g._close_log_files()
        self.groups.clear()
        self._end(list((self.serving or {}).items()))
        self.serving = None

    def serve(self, fmap: FeatureMap, target: Target) -> bool:
        """Start the ``shared`` services of *target* and of the targets it needs, for every start
        state and group until ``end_groups``. False, and none is left, when one is not ready by
        itself: it needs a service of a group, so it is started with those in each state."""
        self.stop()
        self.serving = {}
        try:
            for t in self._with_needs(fmap, target):
                for svc in t.services:
                    if svc.shared:
                        self._serve(t, svc)
        except SandboxError:
            self._end(list(self.serving.items()))
            self.serving = None
            return False
        return True

    @property
    def home_dir(self) -> Path:
        """The folder of this group's ``home`` and ``state``."""
        return self.dir / f"group-{self.n}" if self.n else self.dir

    def _with_needs(self, fmap: FeatureMap, target: Target) -> list[Target]:
        out: list[Target] = []
        for need in target.needs:
            out += [t for t in self._with_needs(fmap, fmap.targets[need]) if t not in out]
        return [*out, target]

    def halt(self) -> None:
        """Stop every service and running command of this sandbox and its groups, and start
        nothing more (a group's own thread may still be running walks)."""
        everyone = (self, *self.groups)
        with self._lock:                   # popen: started before this and in _tasks, or refused
            for s in everyone:
                s.closing = True
        _kill_groups([p for s in everyone for p in
                      [*s._tasks, *(p for _sid, p in [*s.procs, *(s.serving or {}).items()])]])
        for s in everyone:
            s.procs.clear()
            (s.serving or {}).clear()

    def browser_proxy(self) -> str:
        """The URL of the proxy the replay browser and request fixture reach loopback
        through (started on first use, ``core.feature_map.key_proxy``): it adds the
        sandbox key to a request only when ``sandbox_url`` holds for its URL over this
        sandbox's ports as they are then, and reaches no host but loopback."""
        if self._proxy is None:
            header = (CALLER_KEY_HEADER, self.person_key) if self.person_key else None
            mine = {self.first.ports[sid]: port for sid, port in self.ports.items()
                    if self.first.ports.get(sid, port) != port}
            self._proxy = KeyProxy(lambda url: sandbox_url(url, set(self.ports.values())), header,
                                   port_map=mine)
        return self._proxy.start()

    def close_proxy(self) -> None:
        """Stop the browser proxy and every connection it relays (nothing when none), each
        group's too."""
        for s in (self, *self.groups):
            if s._proxy is not None:
                s._proxy.close()
                s._proxy = None

    def close_logs(self) -> None:
        """Close the log files and the ``logs`` folder handle (the files stay)."""
        for s in (self, *self.groups):
            s._close_log_files()
        if self._logs_fd is not None:
            try:
                os.close(self._logs_fd)
            except OSError:
                pass
        self._logs_fd = None

    def _close_log_files(self) -> None:
        for fd in self._log_fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        self._log_fds.clear()

    def log_path(self, name: str) -> Path:
        return self.dir / "logs" / self._log_name(name)

    def _log_name(self, name: str) -> str:
        return f"group-{self._made}-{name}" if self.n else name

    def _log(self, name: str) -> int:
        """The file of log *name* under ``logs/``: created the first time, exclusively and
        without following a link (a name something in the sandbox made first is refused),
        then kept open for every later start that writes to it."""
        fd = self._log_fds.get(name)
        if fd is not None:
            return fd
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
        try:
            if self._logs_fd is not None:
                fd = os.open(self._log_name(name), flags, 0o640, dir_fd=self._logs_fd)
            else:
                fd = os.open(self.log_path(name), flags, 0o640)
        except FileExistsError as exc:
            raise SandboxError("launch failed", f"logs/{name} exists before the sandbox made it "
                               "(something in the sandbox put it there)") from exc
        except OSError as exc:
            raise SandboxError("launch failed", f"logs/{name} could not be made: {exc}") from exc
        self._log_fds[name] = fd
        return fd

    def _tail(self, name: str, lines: int = 5) -> list[str]:
        """The last *lines* lines of log *name*, read from its own file (never by name)."""
        fd = self._log_fds.get(name)
        if fd is None:
            return []
        try:
            if hasattr(os, "pread"):
                size = os.fstat(fd).st_size
                start = max(0, size - _LOG_TAIL_BYTES)
                data = os.pread(fd, size - start, start)
            else:                                      # Windows: no replay user there
                data = self.log_path(name).read_bytes()[-_LOG_TAIL_BYTES:]
        except OSError:
            return []
        return data.decode("utf-8", errors="replace").strip().splitlines()[-lines:]

    def write_new(self, stem: str, suffix: str, text: str) -> Path:
        """A new file directly in the sandbox folder holding *text*: a random name, created
        exclusively, a link never followed; readable by the replay user (its mode keeps the
        folder's ACL entry for that user)."""
        path = self.dir / f"{stem}.{secrets.token_hex(8)}{suffix}"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY, 0o640)
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o640)                   # the umask may have dropped the group bit
            os.write(fd, text.encode("utf-8"))
        finally:
            os.close(fd)
        return path

    def read_new(self, path: Path) -> str:
        """The text of *path*, a file in the sandbox folder a process of the sandbox wrote,
        without following a link at its name (``OSError`` when it is one)."""
        fd = os.open(path, os.O_RDONLY | _NOFOLLOW | _BINARY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise OSError(f"{path} is not a regular file")
            if st.st_size > _READ_NEW_MAX:
                raise OSError(f"{path} is larger than {_READ_NEW_MAX} bytes")
            return fh.read(_READ_NEW_MAX).decode("utf-8", errors="replace")

    def stop_user(self) -> bool:
        """Stop every process of the replay user (this process holds the machine's
        replay-user lock, ``replay_user.resolve``), also one that cleared its tag or left its
        group; at least every tagged one of this sandbox when that cannot run. True when none
        is left (or there is no replay user): only then is nothing changing the sandbox."""
        if self.user is None or not self.dir:
            return True
        left = self.user.kill_all()
        if left is None:
            self.user.kill(self.dir.name + "/", prefix=True)
        if left != 0:
            # the next replay's resolve refuses until they are gone
            logging.getLogger(__name__).warning(
                "feature map: %s process(es) of %s survived the replay",
                "unknown" if left is None else left, self.user.name)
        return left == 0

    def _remove(self, path: Path) -> None:
        """Remove *path*: what the replay user wrote first, as that user, then the rest."""
        if self.user is not None and path.exists():
            self.user.remove(path)
        shutil.rmtree(path, ignore_errors=True)

    def popen(self, argv: list[str], *, cwd: Path, env: Mapping[str, str],
              **kwargs) -> subprocess.Popen:
        """Start *argv* (``_spawn``) as one of this sandbox's running commands (``_tasks``: the
        caller takes it out when it ended or became a service), nothing once ``halt`` ran."""
        if self.closing:
            raise SandboxError("launch failed", "the replay was stopped")
        proc = self._spawn(argv, cwd=cwd, env=env, **kwargs)
        with self._lock:
            stopped = self.closing
            if not stopped:
                self._tasks.add(proc)
        if stopped:
            _kill_group(proc)
            raise SandboxError("launch failed", "the replay was stopped")
        return proc

    def _spawn(self, argv: list[str], *, cwd: Path, env: Mapping[str, str],
               **kwargs) -> subprocess.Popen:
        """Start *argv* in its own process group (session), as the replay user when there is
        one: through sudo, its environment in a file only the two users read, a spawn tag in
        it that ``_kill_group`` stops it by. A ``curl`` bound for this sandbox's own
        services gets the caller key from the header file (``curl_with_key``).
        ``FileNotFoundError`` when the program is not on the environment's PATH."""
        if self.person_key is not None and self.dir is not None:
            argv = curl_with_key(argv, header_file(self.dir), set(self.ports.values()))
        if self.user is None:
            if self.contained:             # this process's own stdin is its line to the outside
                kwargs.setdefault("stdin", subprocess.DEVNULL)
            return subprocess.Popen(argv, cwd=str(cwd), env=dict(env), **kwargs, **NEW_GROUP)
        program = argv[0]
        if os.sep not in program:
            program = shutil.which(program, path=env.get("PATH", "")) or ""
            if not program:
                inside = home_only(argv[0], os.environ.get("PATH", ""))
                if inside:
                    raise FileNotFoundError(
                        f"{argv[0]} is only in {inside}, inside the Hive user's home, which the "
                        "replay user cannot enter; a Hive's own setup installs it outside "
                        "(hive/replay-host.sh, at its next update)")
                raise FileNotFoundError(f"{argv[0]} is not on PATH")
        with self._lock:
            self.first._spawns += 1
            tag = f"{self.dir.name}/{self.first._spawns}"
        envfile = self.write_new(".spawn", ".json", json.dumps({**env, "FEATURE_MAP_SPAWN": tag}))
        cmd = self.user.command("exec", str(envfile), str(cwd), program, *argv[1:], tag=tag)
        kwargs.setdefault("stdin", subprocess.DEVNULL)
        proc = subprocess.Popen(cmd, cwd=str(cwd), env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                                **kwargs, **NEW_GROUP)
        proc.fm_kill = lambda: self.user.kill(tag)       # type: ignore[attr-defined]
        return proc

    # placeholders: {port.<service>}, {sandbox}, {checkout}, {state_dir}, {runtime}
    def expand(self, text: str, ports: Mapping[str, int] | None = None) -> str:
        out = (text.replace("{state_dir}", str(self.state_dir)).replace("{sandbox}", str(self.dir))
               .replace("{checkout}", str(self.checkout)).replace("{runtime}", self.runtime))
        for sid, port in (self.ports if ports is None else ports).items():
            out = out.replace("{port." + sid + "}", str(port))
        return out

    def env(self, target: Target, ports: Mapping[str, int] | None = None) -> dict[str, str]:
        env = allowed_env(self.dir, self.real_home,
                          {k: self.expand(v, ports) for k, v in target.env.items()},
                          own_caches=self.user is None and not self.contained,
                          person_key=self.person_key)
        if self.n:
            # the group is a sandbox of its own to what runs in it: HOME and the state folder
            # are inside the one named here (core.resource_monitor.in_replay_backend)
            env["FEATURE_MAP_SANDBOX"] = str(self.home_dir)
            env["HOME"] = env["USERPROFILE"] = str(self.home_dir / "home")
        if self.user is not None:
            # the replay user has no way into the Hive user's home: its tools are elsewhere
            # (replay_user.shared_dir, and the system tool folders a Hive's root setup
            # installs into, which replay_path always adds), and one found in the home would
            # not start
            env["PATH"] = replay_path(env.get("PATH", ""))
        return env

    def browser_env(self, target: Target) -> dict[str, str]:
        """``env`` as the browser's side of the walks is given it: the first group's ports,
        which the group's proxy sends to its own services."""
        return self.env(target, self.first.ports)

    def _cwd(self, target: Target) -> Path:
        return self.checkout / target.root if target.root else self.checkout

    def _run(self, argv: Iterable[str], target: Target, reason: str, label: str,
             extra_env: Mapping[str, str] | None = None) -> None:
        argv = [self.expand(a) for a in argv]
        log = f"{target.id}-{label}.log"
        withheld = None
        if self.person_key:
            withheld = curl_key_refusal(argv, set(self.ports.values()))
        if withheld:
            # its write would be refused for want of a key: say why, not only "exited 22"
            os.write(self._log(log), f"[feature-map] this curl line runs without the sandbox's "
                                     f"caller key: {withheld}\n".encode("utf-8", "replace"))
        try:
            proc = self.popen(argv, cwd=self._cwd(target),
                              env={**self.env(target), **(extra_env or {})},
                              stdout=self._log(log), stderr=subprocess.STDOUT)
        except FileNotFoundError as exc:
            raise SandboxError(f"needs {argv[0]}", str(exc)) from exc
        except OSError as exc:             # no execute bit, say: this step's failure alone
            raise SandboxError(reason, f"{argv[0]} could not be started: {exc}") from exc
        try:
            proc.wait(timeout=STEP_TIMEOUT_S)
        except subprocess.TimeoutExpired as exc:
            _kill_group(proc)
            raise SandboxError(reason, f"{' '.join(argv)[:200]} did not finish in "
                               f"{STEP_TIMEOUT_S}s") from exc
        except BaseException:
            _kill_group(proc)              # interrupted: never leave its group running
            raise
        finally:
            self._tasks.discard(proc)
        _kill_group(proc)                  # anything it left behind in its group
        if proc.returncode != 0:
            tail = self._tail(log)
            raise SandboxError(reason, f"{' '.join(argv)[:200]} exited {proc.returncode}: "
                               + " | ".join(tail)[:600])

    def prepare(self, fmap: FeatureMap, target: Target) -> None:
        """Choose the ports of *target* and of every target it needs, and run their prepare
        commands, once per target (needs first). The ports are kept for every later start."""
        for need in target.needs:
            if need not in self.prepared:
                self.prepare(fmap, fmap.targets[need])
        if target.id in self.prepared:
            return
        for svc in target.services:
            self.ports.setdefault(svc.id, _free_port(self.ports.values()))
        # prepare runs before (or between) start states: {state_dir} is a folder none of
        # them sees, also when a target is prepared after another one's states ran
        current, self.state_dir = self.state_dir, self.dir / "state" / PREPARE_STATE
        try:
            for i, argv in enumerate(target.prepare):
                self._run(argv, target, "dependencies missing", f"prepare-{i}",
                          self.prepare_env)
        finally:
            self.state_dir = current
        self.prepared.add(target.id)

    def start(self, fmap: FeatureMap, target: Target) -> None:
        """Start the services of *target* and of every target it needs (needs first),
        preparing each one not prepared yet. A target already running is left as it is."""
        for need in target.needs:
            if need not in self.running:
                self.start(fmap, fmap.targets[need])
        if target.id in self.running:
            return
        self.prepare(fmap, target)
        for svc in target.services:
            if svc.shared and self.first.serving is not None:
                self.first._serve(target, svc)
            elif not (svc.shared and self.n):       # the first group's serves this one too
                self._start_service(target, svc, lambda proc, sid=svc.id: self.procs.append((sid, proc)))
        self.running.add(target.id)

    def _serve(self, target: Target, svc: Service) -> None:
        """Have the shared service *svc* running and ready: the one there is, or a new one when
        there is none yet or it ended (a walk may have brought it down). Its ``{state_dir}`` is
        no start state's: it keeps no state."""
        none = str(self.dir / "state" / PREPARE_STATE)
        with self._serve_lock:
            proc = self.serving.get(svc.id)
            if proc is not None and proc.poll() is None:
                return
            if proc is not None:
                self._end([(svc.id, proc)])        # what it left in its group
            self._start_service(
                replace(target, env={k: v.replace("{state_dir}", none) for k, v in target.env.items()}),
                replace(svc, argv=tuple(a.replace("{state_dir}", none) for a in svc.argv)),
                lambda new: self.serving.__setitem__(svc.id, new))

    def _start_service(self, target: Target, svc: Service, note: Callable[[subprocess.Popen], None]) -> None:
        """Start *svc* of *target*, give its process to *note* and wait until it is ready."""
        port = self.ports[svc.id]
        ready = loopback_url(self.expand(svc.ready), f"{svc.id} ready")   # before it starts
        if _answers(port):
            raise SandboxError("port taken", f"127.0.0.1:{port} answers before {svc.id} started")
        log = f"{target.id}-{svc.id}.log"
        self.logs[svc.id] = log
        argv = [self.expand(a) for a in svc.argv]
        try:
            proc = self.popen(argv, cwd=self._cwd(target), env=self.env(target),
                              stdout=self._log(log), stderr=subprocess.STDOUT)
        except FileNotFoundError as exc:
            raise SandboxError(f"needs {argv[0]}", str(exc)) from exc
        except OSError as exc:
            raise SandboxError("launch failed", f"{argv[0]} could not be started: {exc}") from exc
        note(proc)
        self._tasks.discard(proc)
        self._wait_ready(target, svc.id, ready, proc)

    def stop(self) -> None:
        """Stop every running service but the shared ones (each one's whole group), then wait
        until their ports are closed, so the next start finds them free."""
        self._end(self.procs)
        self.procs.clear()
        self.running.clear()

    def _end(self, procs: list[tuple[str, subprocess.Popen]]) -> None:
        ports = [self.ports[sid] for sid, _proc in procs if sid in self.ports]
        _kill_groups([proc for _sid, proc in procs])
        deadline = time.monotonic() + PORT_CLOSE_S
        for port in ports:
            while _answers(port) and time.monotonic() < deadline:
                time.sleep(0.1)

    def fresh_start(self, fmap: FeatureMap, target: Target, state: str) -> None:
        """Begin start state *state* of *target* from fresh services: stop every running
        service but the shared ones, give the state an empty folder (``{state_dir}``), then start
        *target* and the targets it needs again. The state's own setup is ``setup``. A state name two
        targets share names the same folder, emptied again for each."""
        base = self.home_dir / "state"
        folder = base / state
        # the folder is emptied: it must be a direct child of state/ (a state name is an
        # identifier, files._ident; this holds even if a name arrives another way)
        if state == PREPARE_STATE or folder.name != state or folder.resolve().parent != base.resolve():
            raise SandboxError("bad file", f"start state {state[:80]!r} is not a folder name")
        self.stop()
        try:
            if self.user is not None:
                # by now a process of the replay user may have made state/ (or the folder) a
                # link: that user empties and makes it, so nothing outside its reach is touched
                self.user.remove(folder)
                if os.path.lexists(folder):
                    raise OSError(f"{folder} could not be removed")
                self.user.mkdir(folder)
            else:
                if folder.exists():
                    self._remove(folder)
                    if folder.exists():
                        raise OSError(f"{folder} could not be removed")
                folder.mkdir(parents=True)
        except OSError as exc:
            raise SandboxError("launch failed", f"the folder of start state {state} could not "
                               f"be made empty: {exc}") from exc
        self.state_dir = folder
        self.start(fmap, target)

    def _wait_ready(self, target: Target, sid: str, url: str, proc: subprocess.Popen) -> None:
        deadline = time.monotonic() + target.ready_timeout_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                tail = self._tail(self.logs[sid])
                raise SandboxError("launch failed", f"{sid} exited {proc.returncode} before it was "
                                   "ready: " + " | ".join(tail)[:600])
            try:
                with _PROBE.open(url, timeout=2):   # noqa: S310 — loopback readiness URL
                    return
            except urllib.error.HTTPError as exc:
                if exc.code < 500:
                    return                 # it answers: ready
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.3)
        raise SandboxError("not ready", f"{sid} did not answer {url} in {target.ready_timeout_s}s")

    def setup(self, fmap: FeatureMap, target: Target, state: str) -> None:
        """Apply start state *state* of *target* (after ``fresh_start``): its fixture
        copied (from the sandbox copy of the feature folder, ``features``, when there is one;
        by the replay user when there is one), its setup run."""
        st = target.start_states.get(state)
        if st is None:
            raise SandboxError("bad file", f"target {target.id} has no start state {state}")
        if st.fixture:
            src = (self.features or fmap.folder) / st.fixture
            dest = Path(self.expand(st.to)) if st.to else self.home_dir / "fixture" / Path(st.fixture).name
            if not dest.resolve().is_relative_to(self.dir.resolve()):
                raise SandboxError("bad file", f"start state {state} copies outside the sandbox")
            if not src.exists():
                raise SandboxError("bad file", f"fixture {st.fixture} does not exist")
            if self.user is not None:
                # the services already ran as the replay user: the copy is that user's too
                problem = self.user.copy(src, dest)
                if problem:
                    raise SandboxError("launch failed", f"fixture {st.fixture}: {problem}")
            elif not (src.is_dir() or src.is_file()):
                raise SandboxError("bad file", f"fixture {st.fixture} does not exist")
            else:
                try:
                    if src.is_dir():
                        shutil.copytree(src, dest, dirs_exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dest)
                except OSError as exc:         # this state's failure alone
                    raise SandboxError("launch failed", f"fixture {st.fixture}: {exc}") from exc
        for i, argv in enumerate(st.setup):
            self._run(argv, target, "launch failed", f"setup-{state}-{i}")
