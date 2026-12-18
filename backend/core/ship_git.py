"""ship_git — the git SHIP fetches and pushes with: never the repository's own config or
hooks (core/ship_engine floors 1 and 2, its delivery's fetch; desktop and SSH machine Hive
alike).

Whatever can write a checkout's ``.git/config`` or its hooks (an agent runs as the same user
as the daemon, on the person's desktop as on a Hive) could otherwise send SHIP's push
elsewhere with no race: ``core.sshCommand``, ``http.proxy`` with ``http.sslVerify=false``,
``remote.origin.receivepack``, ``url.*.insteadOf`` / ``pushInsteadOf``,
``remote.origin.pushurl``, a ``.git/hooks/pre-push`` or ``core.hooksPath`` (code run inside
SHIP's push, outside every session gate); and git would read that config again after any
check of it. So no fetch or push of SHIP's runs with the checkout as its repository:

- **The git dir.** Each fetch and push runs as ``git --git-dir=<its own dir>`` with
  ``GIT_OBJECT_DIRECTORY`` the checkout's object store (``_objects``), so the commits it
  pushes are the checkout's and what it fetches lands where the pass reads it (the checks
  run on the checkout's own refs, ``refs/remotes/origin/<b>`` included). That dir is made
  for the one run with ``mkdtemp`` (0700) under ``<ship ledger dir>/git`` (core/ship_ledger
  ``state_dir``, a control file location, core/protected_paths ``ship_ledger_rule``) and
  removed afterwards (``_session``): its ``HEAD``, an empty ref store and a ``config``
  SwarmAI writes, nothing else. After git ran, that config and the ``GIT_CONFIG_GLOBAL``
  file must still be the bytes SwarmAI wrote, else the run fails (fail closed). A fetch
  first sets ``SEED_REF`` to the local branch's tip, so it names what the checkout has and
  downloads only what is new. An ``objects/info/alternates`` link was the reviewers' first
  shape; it would keep fetched objects out of the checkout, where every floor reads them,
  so the store itself is named. Writing the fetched objects there is what the person's own
  ``git fetch`` does.
- **The URL** is the one SHIP decided on (core/ship_policy ``ship_url``: on the Hive the
  work order's recorded URL; on the desktop the origin read once when the person granted,
  or, for a grant given before grants recorded it, an https or ssh origin whose host and
  path are the grant's key), handed to git as the remote itself, never a remote name the
  checkout's config resolves. ``normalize_url`` is how two URLs are compared: scheme, user,
  host, port and path exactly (a key that drops scheme, port or user is not enough), and a
  URL carrying a password or token (any userinfo of an ``http(s)`` URL), a transport helper
  (``ext::``, ``<x>::``), a query or a fragment is none SHIP uses. Nor is a local path or
  ``file://`` URL (``usable_url``), unless it is the one the person recorded at grant
  time: a local target runs that repository's own receive hooks as the daemon, so every
  other run has ``protocol.file.allow=never``.
- **The config** git reads is SwarmAI's alone: ``GIT_CONFIG_NOSYSTEM=1``, a
  ``GIT_CONFIG_GLOBAL`` file SwarmAI writes and the git dir's own config above. It carries
  what reaching the remote needs from the person's own setup (``carried``): every
  ``credential.*`` and ``credential.<url>.*`` entry, every ``http.*`` and ``http.<url>.*``
  entry but ``sslVerify`` (proxies, CAs, client certificates, Windows' ``sslBackend``),
  ``core.sshCommand``, ``core.askPass`` and ``ssh.variant``. They are read at daemon start
  (``prime``) in one ``git config --show-scope`` from the filesystem root, from every scope
  that is the person's own: system, global, and a git build's built-in file (scope
  ``unknown``: Apple Git keeps ``credential.helper=osxkeychain`` there, which ``--system``
  does not read and ``GIT_CONFIG_NOSYSTEM`` turns off), never a repository's. A read that
  fails is tried again at the next use, never cached as empty. No ``url.*`` rewrite in
  git's config: the person's own ``insteadOf`` / ``pushInsteadOf`` rules (an ``https://``
  origin they push over ssh) are applied by SwarmAI to the decided URL (``rewritten``), so
  the URL git is handed is the one shown; a repository's rules never apply, and a rewrite
  that leads to a local repository is refused. Their SSH config and keys are read by ssh
  itself from their home as before. On the command line, which no config file overrides:
  ``core.hooksPath=/dev/null``, no gc or maintenance (the object store is the person's and
  the git dir's refs are not theirs), no commit-graph, multi-pack-index or bitmaps (files
  of the store a writer of it could make lie), ``protocol.ext.allow=never`` and
  ``protocol.file.allow`` as above.
- **Git LFS**: its upload ran in the pre-push hook SHIP no longer runs, so a repository
  that keeps content in LFS (``uses_lfs``: ``filter=lfs`` in a ``.gitattributes`` of the
  commit sent, or ``git lfs`` in the checkout's pre-push hook) gets it from here
  (``lfs_upload``): git-lfs's own pre-push entry, handed the one ref line git gives a hook
  (only the new commits are scanned), to the decided URL, in its own git dir with this
  isolation, the checkout's LFS store (``lfs.storage``) and the endpoint SwarmAI derives
  (``lfs_url``; a tracked ``.lfsconfig``, which any commit can change, never chooses it).
  Without git-lfs, or when whether LFS is used cannot be told, core/ship_engine sends
  nothing (``settings_invalid``).
- **Delivery by command**: the person's deliver and readback commands are the person's
  tools and run with their own git config (their identity, rewrites, credential helpers).
  The checkout's own config, which anything that writes the checkout can change, may hold
  only what clone, worktree, LFS and a hook manager write, with origin the decided URL
  (``checkout_refusal``, an allowlist checked before and after each command: a change
  while one ran makes what it did untrusted); anything else delivers nothing, the entry
  named. An entry the checkout gains while a command runs that would run a program on a
  transport (hooks, fsmonitor, ``ext::``, ``git://`` with its proxy, a local transport but
  to a local target the person granted), reach the person's credential helpers, askpass or
  ssh, or sign is pinned at command level to the person's own, read in the checkout so
  their ``includeIf`` sections apply (``command_env``). What git gives no later entry the
  last word on is named there (``http.*`` with its proxies and TLS settings, a diff or
  filter driver, an editor, a ``pushurl``): such an entry acts once, for the seconds a
  command runs, and the check after it refuses the delivery, names it and asks for the
  credentials it could reach to be rotated.
- **Hooks stay out on purpose**: a repository's ``pre-push`` hook no longer runs on
  SHIP's push (nor any hook of the checkout's, nor the person's global
  ``core.hooksPath``). A hook is code that runs inside SHIP's push, outside every session
  gate, and it is not needed to reach the remote (as a credential helper or an SSH command
  is): a repository's hook can be replaced by anything that writes the checkout, and a
  global hook script by anything that writes the person's files. What a pre-push check
  catches is SHIP's own floor 3 (a repository's ``[ship] scans``, a secret scan among them)
  before the push, and the repository's CI after it. A ``core.hooksPath`` of the person's
  own (global, else system) is named in the daemon log at start and in the ``ship
  status`` answer (``persons_hooks_not_run``, from ``persons_hooks``; the CLI shows it, the
  desktop's RepoShip does not), so a machine-wide hook they rely on is seen not to run.
- **A shallow clone** keeps its shallow file (``GIT_SHALLOW_FILE``): it bounds history,
  never where a push goes.

Known limits: the daemon's own environment applies (``GIT_SSH_COMMAND`` and proxies the
person set for the daemon), and so does a credential helper of the person's own config:
both are the person's, which an agent on this machine could also change (as it could their
shell profile). The object store is the checkout's: a planted object can only make the push
send a wrong pack, which the remote refuses, never send it elsewhere.

Public: ``normalize_url``, ``same_url``, ``usable_url``, ``is_local``, ``rewritten``,
``prime``, ``carried``, ``persons_hooks``, ``run``, ``fetch``, ``pushed``, ``uses_lfs``,
``git_lfs``, ``lfs_url``, ``lfs_upload``, ``LFS_HOOK``, ``checkout_config``, ``checkout_refusal``,
``command_env``, ``CARRIED``, ``PERSON_SCOPES``, ``SEED_REF``.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import shlex
import subprocess
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: single keys of the person's own config SHIP's git carries (lowercase, as git lists them),
#: besides every ``credential.*`` / ``credential.<url>.*`` and ``http.*`` / ``http.<url>.*``
#: entry but ``sslVerify`` (``carried``)
CARRIED = ("core.sshcommand", "core.askpass", "ssh.variant")
#: the scopes of git's config that are the person's own, never a repository's
#: (``unknown``: a git build's own built-in file, such as Apple Git's, which holds
#: ``credential.helper=osxkeychain`` and which ``--system`` does not read)
PERSON_SCOPES = ("system", "global", "unknown")
#: given on the command line of every SHIP fetch and push: no config file overrides them
_FIXED = ("core.hooksPath=/dev/null", "core.fsmonitor=false", "core.commitGraph=false",
          "core.multiPackIndex=false", "gc.auto=0", "maintenance.auto=false",
          "fetch.writeCommitGraph=false", "fetch.recurseSubmodules=false",
          "push.recurseSubmodules=no", "push.followTags=false", "push.gpgSign=false",
          "pack.useBitmaps=false", "pack.writeBitmaps=false",
          "protocol.ext.allow=never", "core.quotepath=off")
#: what ``protocol.file.allow`` is for a run: a local path or ``file://`` target only when it
#: is the URL the person recorded at grant time (``allow_file``); never otherwise, since a
#: local push runs the target repository's own receive hooks as the daemon
_FILE_NEVER = "protocol.file.allow=never"
_FILE_OK = "protocol.file.allow=always"
#: the environment never handed to SHIP's git (it would point git elsewhere or add config)
_DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
             "GIT_REFLOG_ACTION", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
             "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE", "XDG_CONFIG_HOME")
_DEFAULT_PORT = {"ssh": 22, "https": 443, "http": 80, "git": 9418}
_SSH_SCHEMES = ("ssh", "git+ssh", "ssh+git")
_HELPER = re.compile(r"[A-Za-z0-9][A-Za-z0-9+.-]*::")
_SCP = re.compile(r"(?:(?P<user>[^@/:\s]+)@)?(?P<host>[^@/:\s\[\]]+):(?P<path>.+)")
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
GIT_TIMEOUT_S = 30.0


# ── URLs ────────────────────────────────────────────────────────────────────

def normalize_url(url: object) -> Optional[str]:
    """The canonical form two URLs are compared by: ``<scheme>://[user@]host[:port]<path>``
    (scheme lowercased, ``git+ssh`` / ``ssh+git`` read as ``ssh``, host lowercased, a default
    port dropped, the path exactly as written), ``scp:[user@]host:<path>`` for git's
    ``host:path`` form with a path relative to the login's home (``host:/abs`` is
    ``ssh://host/abs``), ``file://<path>`` for a local repository (an absolute path or a
    ``file://`` URL). None for anything SHIP never fetches from or pushes to: an empty or
    non-string value, a control character or a space outside a local path, a password, any
    userinfo of an ``http(s)`` URL (a token is written there), a transport helper
    (``ext::...``), a query or fragment, an unknown scheme, a relative path."""
    if not isinstance(url, str):
        return None
    u = url.strip()
    if not u or any(ord(c) < 32 or ord(c) == 127 for c in u):
        return None
    if "://" not in u and (u.startswith("/") or (os.name == "nt" and os.path.isabs(u))):
        return "file://" + os.path.normpath(u).replace("\\", "/")
    if _HELPER.match(u) or any(c.isspace() for c in u):
        return None
    if "://" not in u:
        m = _SCP.fullmatch(u)
        if m is None or (os.name == "nt" and len(m.group("host")) < 2):   # ``C:x``: a drive
            return None
        user, host, path = m.group("user"), m.group("host").lower(), m.group("path")
        if ":" in (user or "") or not path:
            return None
        if path.startswith("/"):
            return f"ssh://{user + '@' if user else ''}{host}{path}"
        return f"scp:{user + '@' if user else ''}{host}:{path}"
    try:
        parts = urlsplit(u)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme in _SSH_SCHEMES:
        scheme = "ssh"
    if scheme not in (*_DEFAULT_PORT, "file") or parts.query or parts.fragment \
            or "?" in u or "#" in u:
        return None
    if parts.password is not None or (parts.username is not None and scheme != "ssh"):
        return None
    path = parts.path
    if scheme == "file":
        if parts.netloc not in ("", "localhost") or not path.startswith("/"):
            return None
        return "file://" + path
    host = (parts.hostname or "").lower()
    if not host or not path.startswith("/"):
        return None
    if parts.netloc.startswith("["):
        host = f"[{host}]"
    user = parts.username
    if user is not None and not user:
        return None
    netport = "" if port is None or port == _DEFAULT_PORT[scheme] else f":{port}"
    return f"{scheme}://{user + '@' if user else ''}{host}{netport}{path}"


def same_url(a: object, b: object) -> bool:
    """Whether *a* and *b* are one URL SHIP uses (``normalize_url`` of both, equal)."""
    na = normalize_url(a)
    return na is not None and na == normalize_url(b)


def is_local(url: object) -> bool:
    """Whether *url* names a repository on this machine (a path or ``file://``)."""
    n = normalize_url(url)
    return bool(n and n.startswith("file://"))


def usable_url(url: object, allow_local: bool = False) -> Optional[str]:
    """*url* stripped when it is one SHIP fetches from and pushes to, else None. A local
    path or ``file://`` URL is one only with *allow_local*: the URL the person recorded at
    grant time (core/ship_policy ``ship_url``), never one read from a work order, a ledger
    pin, a toolkit default or a url rewrite (a local push runs the target repository's own
    receive hooks as the daemon)."""
    if not isinstance(url, str) or normalize_url(url) is None:
        return None
    if is_local(url) and not allow_local:
        return None
    return url.strip()


# ── the person's setup, read at daemon start ────────────────────────────────

_PERSON: "list[Optional[tuple[tuple[str, str], ...]]]" = [None]
#: the person's own ``core.hooksPath`` as ``prime`` last read it whole (never carried:
#: ``persons_hooks``): its value, whether it is known, whether a read was tried
_HOOKS: dict = {"value": None, "known": False, "tried": False}
HOOKS_KEY = "core.hookspath"
#: ``persons_hooks`` while the person's git config has never been read whole
HOOKS_UNKNOWN = "unknown"
_PERSON_LOCK = threading.Lock()


def _neutral_env() -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in _DROP_ENV and not k.startswith("GIT_CONFIG")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return env


def _person_env() -> dict:
    """The daemon's environment for reading the person's own git config: nothing that names
    a repository or adds config (``GIT_CONFIG_*`` dropped, so neither ``GIT_CONFIG_NOSYSTEM``
    nor a parameter applies), their ``XDG_CONFIG_HOME`` kept."""
    env = {k: v for k, v in os.environ.items()
           if (k not in _DROP_ENV or k == "XDG_CONFIG_HOME") and not k.startswith("GIT_CONFIG")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return env


def _scoped(out: bytes) -> "list[tuple[str, str, str]]":
    """(scope, key, value) of ``git config --show-scope --list -z`` output, in git's order:
    each entry is ``<scope>\\0<key>\\n<value>\\0`` (a key without a value has no ``\\n``)."""
    parts = out.decode("utf-8", "replace").split("\0")
    rows = []
    for i in range(0, len(parts) - 1, 2):
        key, nl, value = parts[i + 1].partition("\n")
        if key:
            # a key written with no value (``[credential] useHttpPath``) is git's true; its
            # value is None, never "" (which git reads as false)
            rows.append((parts[i], key, value if nl else None))
    return rows


def _read_person(real: Optional[Path] = None) -> "Optional[list[tuple[str, str]]]":
    """(key, value) of every entry of the person's own config git would apply, in git's
    order of precedence (system, global, and a git build's built-in file, scope
    ``unknown``), read in one ``git config --show-scope --includes --list``: from the
    filesystem root with no repository named, or, with *real*, in that checkout, so the
    person's ``includeIf`` sections for it apply as their own git applies them there (an
    entry of scope ``local``, ``worktree`` or ``command``, the checkout's own included
    files among them, is never taken); None when git did not answer or could not read a
    file of it (read again at the next use)."""
    where = ["-C", str(real)] if real is not None else []
    try:
        r = subprocess.run(["git", *where, "config", "--show-scope", "--includes", "--list",
                            "-z"], capture_output=True, timeout=GIT_TIMEOUT_S, env=_person_env(),
                           cwd=os.path.abspath(os.sep), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None                       # git did not answer: read again at the next use
    if r.returncode != 0:
        return None                       # a file git could not read: read again
    return [(k, v) for scope, k, v in _scoped(r.stdout) if scope in PERSON_SCOPES]


def carried(key: str) -> bool:
    """Whether SHIP's git carries the person's *key*: every ``credential.*`` and
    ``credential.<url>.*``, every ``http.*`` and ``http.<url>.*`` but ``sslVerify`` (proxies,
    CAs, client certificates, ``sslBackend``), ``core.sshCommand``, ``core.askPass``,
    ``ssh.variant``, and the url rewrites SwarmAI applies itself (``rewritten``)."""
    k = key.lower()
    if k.startswith("credential.") or k in CARRIED:
        return True
    if k.startswith("http."):
        return not k.endswith(".sslverify")
    return k.startswith("url.") and k.endswith((".insteadof", ".pushinsteadof"))


def _rewrite_rule(key: str) -> "Optional[tuple[str, str]]":
    """(kind, base) of a ``url.<base>.insteadOf`` / ``pushInsteadOf`` key, else None."""
    k = key.lower()
    for kind in ("pushinsteadof", "insteadof"):
        if k.startswith("url.") and k.endswith("." + kind):
            return kind, key[4:-len(kind) - 1]
    return None


def rewritten(url: str, push: bool) -> str:
    """*url* as the person's own GLOBAL ``url.<base>.insteadOf`` / ``pushInsteadOf`` rules
    rewrite it, as git does (the longest matching prefix wins; for a push a
    ``pushInsteadOf`` rule first, else an ``insteadOf`` one), never a repository's rules:
    SHIP's git itself applies no rewrite, so what it is handed is exactly this URL. *url*
    as it is when no rule matches."""
    best: "dict[str, tuple[int, str]]" = {}
    for key, value in prime():
        rule = _rewrite_rule(key)
        if rule is None or not value or not url.startswith(value):
            continue
        kind, base = rule
        if len(value) > best.get(kind, (-1, ""))[0]:
            best[kind] = (len(value), base)
    for kind in (("pushinsteadof", "insteadof") if push else ("insteadof",)):
        if kind in best:
            n, base = best[kind]
            return base + url[n:]
    return url


def prime() -> "tuple[tuple[str, str], ...]":
    """Read once what SHIP's git carries from the person's own setup (module doc): every
    ``carried`` entry of their system, global and built-in config, in git's order. Called
    at daemon start; a read that fails is tried again at the next use, never cached; a later
    change of their config is taken at the next start."""
    with _PERSON_LOCK:
        if _PERSON[0] is None:
            rows = _read_person()
            _HOOKS["tried"] = True
            if rows is None:
                logger.warning("ship_git: the person's git config could not be read; read "
                               "again at the next fetch or push")
                return ()
            # git's own precedence: the last value read wins
            hooks = [v for k, v in rows if k.lower() == HOOKS_KEY]
            _HOOKS.update(value=hooks[-1] if hooks else None, known=True)
            got = tuple((k, v) for k, v in rows if carried(k))
            _PERSON[0] = got
            if _HOOKS["value"]:
                logger.warning("ship_git: the person's core.hooksPath (%s) is not run on SHIP's "
                               "fetches and pushes: SHIP's [ship] scans and the repository's "
                               "CI are their checks", _HOOKS["value"])
            logger.debug("ship_git: %d entries of the person's git config carried", len(got))
        return _PERSON[0]


def persons_hooks() -> Optional[str]:
    """The person's own ``core.hooksPath`` (their global config's, else their system
    config's, as ``prime`` last read them whole), which SHIP's git never runs; None when
    they set none; ``HOOKS_UNKNOWN`` while their config has not been read whole. Shown by
    ``ship status`` (core/ship_engine, ``persons_hooks_not_run``: the CLI and the route's
    answer) next to the daemon log's line at start, so a machine-wide pre-push hook of
    theirs is seen not to be part of SHIP's push. Reads nothing itself once a read was
    tried (a status poll never waits on git); ``prime`` reads again at the next fetch or
    push."""
    if not _HOOKS["tried"]:
        prime()
    return _HOOKS["value"] if _HOOKS["known"] else HOOKS_UNKNOWN


def _quote(value: str) -> str:
    return '"' + (value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
                  .replace("\t", "\\t").replace("\b", "\\b")) + '"'


def _entry_text(key: str, value: Optional[str]) -> Optional[str]:
    """*key* = *value* as a config file line; a key with no value (None) is written bare, as
    git's true."""
    section, dot, rest = key.partition(".")
    if not dot or not rest:
        return None
    sub, dot2, name = rest.rpartition(".")
    if not re.fullmatch(r"[A-Za-z0-9-]+", name) or not re.fullmatch(r"[A-Za-z0-9.-]+", section):
        return None
    head = f'[{section} "{sub.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"]' \
        if dot2 else f"[{section}]"
    if value is None:
        return f"{head}\n\t{name}\n"
    return f"{head}\n\t{name} = {_quote(value)}\n"


#: the git dirs older than this under ``_root`` belong to no live run (a process that died)
_STALE_S = 24 * 3600
_SWEPT: "set[str]" = set()


def _root() -> Path:
    """``<ship ledger dir>/git`` (0700). The first call in a process removes what is no live
    run's there: the shared files of the layout before per-run dirs (a ``gitconfig`` file
    and a ``<repo key>`` dir per repository) and a run's dir older than a day."""
    from core import ship_ledger
    d = ship_ledger.state_dir() / "git"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    if str(d) not in _SWEPT:
        _SWEPT.add(str(d))
        import time
        for p in d.iterdir():
            try:
                ours = p.name.startswith(("run-", "cmd-", "chk-"))
                if ours and time.time() - p.lstat().st_mtime < _STALE_S:
                    continue
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink()
            except OSError:
                continue
    return d


def _global_text() -> str:
    """SHIP's ``GIT_CONFIG_GLOBAL``: what ``prime`` carried, no url rewrite (SwarmAI applies
    those itself, ``rewritten``) and no hooks path."""
    lines = ["# written by SwarmAI's SHIP for one fetch or push; checked after it ran\n"]
    for key, value in prime():
        text = None if _rewrite_rule(key) else _entry_text(key, value)
        if text:
            lines.append(text)
    return "".join(lines)


# ── the git dir ─────────────────────────────────────────────────────────────

def _common(real: Path) -> Path:
    """The checkout *real*'s common git dir. LedgerError when git cannot name it."""
    from core import ship_ledger
    _rc, out = ship_ledger._git(real, "rev-parse", "--git-common-dir", ok=(0,))
    return (real / out.strip()).resolve()


def _objects(real: Path) -> "tuple[Path, str, Optional[Path]]":
    """The checkout *real*'s object store, object format and shallow file (None: not a
    shallow clone). LedgerError when git cannot name them."""
    from core import ship_ledger
    common = _common(real)
    rc, fmt = ship_ledger._git(real, "rev-parse", "--show-object-format", ok=(0, 128, 129))
    fmt = fmt.strip() if rc == 0 and fmt.strip() in ("sha1", "sha256") else "sha1"
    objects = common / "objects"
    if not objects.is_dir():
        raise ship_ledger.LedgerError(f"{real.name} has no object store")
    shallow = common / "shallow"
    return objects, fmt, shallow if shallow.is_file() else None


#: the private ref namespace of SwarmAI's git dir (a fetch's ``have``: never sent anywhere)
SEED_REF = "refs/swarm-ship/local"


class _Session:
    """One fetch or upload's own git dir (module doc): made with ``mkdtemp`` (0700) under the
    protected ship dir and removed afterwards; ``changed`` says whether its config or its
    ``GIT_CONFIG_GLOBAL`` file are no longer the bytes SwarmAI wrote (then the run is not
    trusted: fail closed)."""

    def __init__(self, d: Path, env: dict, written: "dict[Path, bytes]"):
        self.dir, self.env, self._written = d, env, written

    def changed(self, tolerated: "Optional[re.Pattern]" = None) -> Optional[str]:
        """Why the run is not trusted (None: its files are SwarmAI's). *tolerated*: keys the
        program run may add to the git dir's own config (git-lfs records a server's access
        mode there, ``lfs.<url>.access``): the config read as entries must then be what
        SwarmAI wrote plus only such keys. The ``GIT_CONFIG_GLOBAL`` file must be
        byte-equal."""
        for path, body in self._written.items():
            try:
                now = path.read_bytes()
            except OSError:
                return f"{path.name} of SHIP's git dir is gone"
            if now == body:
                continue
            if tolerated is not None and path.name == "config":
                before, after = _file_entries(body), _file_entries(now)
                if before is not None and after is not None and \
                        all(e in after for e in before) and \
                        all(tolerated.fullmatch(k.lower()) for k, _v in after if (k, _v) not in before):
                    continue
            return f"{path.name} of SHIP's git dir changed while git ran"
        return None


def _file_entries(body: bytes) -> "Optional[list[tuple[str, Optional[str]]]]":
    """(key, value) of a config file's bytes as git reads them; None when git cannot."""
    with tempfile.NamedTemporaryFile(dir=str(_root()), prefix="chk-", delete=False) as fh:
        fh.write(body)
        name = fh.name
    try:
        r = subprocess.run(["git", "config", "--file", name, "--show-scope", "--list", "-z"],
                           capture_output=True, timeout=GIT_TIMEOUT_S, env=_neutral_env(),
                           cwd=os.path.abspath(os.sep), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        os.unlink(name)
    return [(k, v) for _s, k, v in _scoped(r.stdout)] if r.returncode == 0 else None


@contextmanager
def _session(real: Path) -> "Iterator[_Session]":
    objects, fmt, shallow = _objects(real)
    d = Path(tempfile.mkdtemp(prefix="run-", dir=str(_root())))
    try:
        for sub in ("objects", "refs/heads", "refs/tags", "refs/remotes"):
            (d / sub).mkdir(parents=True)
        (d / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        cfg = ("[core]\n\trepositoryformatversion = 1\n\tbare = true\n"
               "[extensions]\n\tobjectformat = sha256\n") if fmt == "sha256" else \
            "[core]\n\trepositoryformatversion = 0\n\tbare = true\n"
        (d / "config").write_text(cfg, encoding="utf-8")
        glob = d / "swarm-gitconfig"
        glob.write_text(_global_text(), encoding="utf-8")
        env = _neutral_env()
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(glob),
                   GIT_OBJECT_DIRECTORY=str(objects), GIT_NO_REPLACE_OBJECTS="1",
                   GIT_OPTIONAL_LOCKS="0")
        if shallow is not None:
            # a shallow clone's history ends where its shallow file says (git's own run in
            # the checkout read it there): history, never where the work is sent
            env["GIT_SHALLOW_FILE"] = str(shallow)
        yield _Session(d, env, {d / "config": (d / "config").read_bytes(),
                                glob: glob.read_bytes()})
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _exec(sess: _Session, args: "list[str]", timeout: float, stdout=None,
          allow_file: bool = False, extra: "tuple[str, ...]" = (),
          stdin=None) -> "tuple[Optional[int], str, str]":
    from core import ci_reader
    fixed = (*_FIXED, _FILE_OK if allow_file else _FILE_NEVER, *extra)
    argv = ["git", f"--git-dir={sess.dir}", *[w for kv in fixed for w in ("-c", kv)], *args]
    try:
        p = ci_reader._bounded(argv, timeout=timeout, env=sess.env, cwd=str(sess.dir),
                               stdout=stdout, stdin=stdin)
    except subprocess.TimeoutExpired:
        logger.warning("ship_git: git %s timed out after %ss", args[0], timeout)
        return None, "", "timed out"
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", type(e).__name__
    out = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else ""
    return p.returncode, out, (p.stderr or b"").decode("utf-8", "replace")


def _unchanged(sess: _Session, rc: Optional[int], err: str) -> "tuple[Optional[int], str]":
    why = sess.changed()
    if why:
        logger.warning("ship_git: %s; the run is not trusted", why)
        return 1, why
    return rc, err


_NO_DIR = "SHIP's git dir could not be made"


def run(real: Path, args: "list[str]", timeout: float, *, stdout=None,
        allow_file: bool = False) -> "tuple[Optional[int], str]":
    """Run ``git <args>`` for the checkout *real* in its own fresh git dir (module doc),
    bounded (the process group is killed at *timeout*); (exit code or None when it timed
    out or could not start, stderr). *args* name the URL themselves (``push_argv``,
    ``fetch_argv`` of core/ship_engine). *allow_file*: the URL is the local one the person
    recorded at grant time. A git dir whose config changed while git ran fails the run."""
    from core import ship_ledger
    try:
        with _session(real) as sess:
            rc, _out, err = _exec(sess, args, timeout, stdout=stdout, allow_file=allow_file)
            return _unchanged(sess, rc, err)
    except (OSError, ship_ledger.LedgerError) as e:
        logger.warning("ship_git: SHIP's git dir for %s could not be made (%s)", real.name, e)
        return None, _NO_DIR


def fetch(real: Path, branch: str, args: "list[str]", timeout: float, *,
          allow_file: bool = False) -> "tuple[Optional[int], str]":
    """Floor 2's fetch for the checkout *real*: *args* (core/ship_engine ``fetch_argv``,
    into ``refs/remotes/origin/<branch>`` with no ``+``) run in a fresh git dir whose
    tracking ref is first set to the checkout's (so a rewritten origin is refused as before:
    not a fast-forward) and whose ``SEED_REF`` holds the local branch's tip (so the fetch
    names what the checkout has and does not download its whole history); then the
    checkout's ``refs/remotes/origin/<branch>`` is set to what was fetched (from the value
    it had: a ref the person's own fetch moved meanwhile is left as it is and the fetch
    reported failed). No hook runs in the checkout. (exit code or None, stderr), as ``run``."""
    from core import ship_ledger
    ref = f"refs/remotes/origin/{ship_ledger._check_branch(branch)}"
    try:
        with _session(real) as sess:
            before = ship_ledger._remote_tip(real, branch)
            lrc, local = ship_ledger._git(real, "rev-parse", "--verify", "--quiet",
                                          f"refs/heads/{branch}^{{commit}}", ok=(0, 1, 128))
            for name, sha in ((ref, before), (SEED_REF, local.strip() if lrc == 0 else None)):
                if sha and _SHA.fullmatch(sha):
                    rc, _o, err = _exec(sess, ["update-ref", name, sha], GIT_TIMEOUT_S)
                    if rc != 0:
                        return rc, err
            rc, _o, err = _exec(sess, args, timeout, allow_file=allow_file)
            rc, err = _unchanged(sess, rc, err)
            if rc != 0:
                return rc, err
            rc2, out, err2 = _exec(sess, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                                   GIT_TIMEOUT_S)
    except (OSError, ship_ledger.LedgerError) as e:
        logger.warning("ship_git: SHIP's git dir for %s could not be made (%s)", real.name, e)
        return None, _NO_DIR
    tip = out.strip()
    if rc2 != 0 or not _SHA.fullmatch(tip):
        return 1, err2 or "the fetched tip could not be read"
    if tip == before:
        return 0, err
    why = _set_tracking(real, ref, tip, before, "fetch")
    return (0, err) if why is None else (1, why)


# ── Git LFS: its upload ran in the pre-push hook SHIP no longer runs ───────

def git_lfs() -> Optional[str]:
    """The ``git-lfs`` program on the daemon's PATH, or None."""
    return shutil.which("git-lfs")


def uses_lfs(real: Path, sha: str) -> Optional[bool]:
    """Whether the checkout *real* keeps content in Git LFS at commit *sha*: a
    ``.gitattributes`` of that commit names ``filter=lfs``, or the checkout's pre-push hook
    (its hooks dir, or its own ``core.hooksPath``) runs ``git lfs``. Then sending the
    commits without the LFS upload would land pointer files only. None when it cannot be
    told (git could not search the commit, or the checkout's git dir cannot be named):
    core/ship_engine then sends nothing, as it never reads "could not check" as "no"."""
    from core import ship_ledger
    try:
        rc, _ = ship_ledger._git(real, "grep", "-q", "-I", "-e", "filter=lfs", sha, "--",
                                 ":(glob)**/.gitattributes", ok=(0, 1, 128))
        if rc == 0:
            return True
        if rc != 1:
            return None                   # git could not search it: unknown, never "no"
        common = _common(real)
    except ship_ledger.LedgerError:
        return None
    hooks = [common / "hooks" / "pre-push"]
    for _scope, key, value in checkout_config(real) or []:
        if key.lower() == HOOKS_KEY and value:
            hooks.append((real / os.path.expanduser(value)).resolve() / "pre-push")
    for h in hooks:
        try:
            if "git lfs" in h.read_text(encoding="utf-8", errors="replace")[:200_000]:
                return True
        except OSError:
            continue
    return False


def lfs_url(url: str) -> str:
    """The Git LFS endpoint of *url* as git-lfs derives it (``<url>.git/info/lfs`` for
    http(s); the URL itself for ssh, where git-lfs asks the server), set explicitly so a
    tracked ``.lfsconfig`` (a file any commit can change) never chooses it."""
    n = normalize_url(url) or ""
    if not n.startswith(("https://", "http://")):
        return url
    base = url.rstrip("/")
    return (base if base.endswith(".git") else base + ".git") + "/info/lfs"


#: what git-lfs may add to the git dir's own config while it uploads: the access mode it
#: learned from the server (``lfs.<url>.access``), which it records with ``git config``
_LFS_TOLERATED = re.compile(r"lfs\..*\.access")


def lfs_upload(real: Path, url: str, branch: str, sha: str, origin: Optional[str],
               timeout: float) -> "tuple[Optional[int], str]":
    """Upload the LFS objects of the commits ``origin..sha`` to *url* (the decided URL) as
    the person's pre-push hook did: git-lfs's ``pre-push`` with the one ref line git hands a
    hook (``refs/heads/<branch> <sha> refs/heads/<branch> <origin or zeros>``) on its
    stdin, so only the new commits are scanned. It runs in a fresh git dir with the isolated
    environment, the checkout's LFS store (``lfs.storage``) and the endpoint SwarmAI
    derived (``lfs.url``); an https endpoint's access mode is set up front
    (``lfs.<endpoint>.access=basic``: an upload always authenticates), and the one thing
    git-lfs may still add to the git dir's config is an access mode (``changed``). (exit
    code or None, stderr), as ``run``."""
    from core import ship_ledger
    endpoint = lfs_url(url)
    extra = [f"lfs.storage=", f"lfs.url={endpoint}", "lfs.locksverify=false"]
    if endpoint.startswith(("https://", "http://")):
        extra.append(f"lfs.{endpoint}.access=basic")
    zero = "0" * len(sha)
    try:
        ref = f"refs/heads/{ship_ledger._check_branch(branch)}"
        line = f"{ref} {sha} {ref} {origin if origin and _SHA.fullmatch(origin) else zero}\n"
        extra[0] = f"lfs.storage={_common(real) / 'lfs'}"
        with _session(real) as sess:
            stdin = sess.dir / "lfs-refs"
            stdin.write_text(line, encoding="utf-8")
            with open(stdin, "rb") as fh:
                rc, _o, err = _exec(sess, ["lfs", LFS_HOOK, url, url], timeout,
                                    extra=tuple(extra), stdin=fh)
            why = sess.changed(_LFS_TOLERATED)
            if why:
                logger.warning("ship_git: %s; the LFS upload is not trusted", why)
                return 1, why
            return rc, err
    except (OSError, ship_ledger.LedgerError) as e:
        logger.warning("ship_git: SHIP's git dir for %s could not be made (%s)", real.name, e)
        return None, _NO_DIR


#: git-lfs's subcommand a pre-push hook runs: it reads the hook's ref lines on stdin
LFS_HOOK = "pre-push"


# ── the checkout's own config: read, never applied ─────────────────────────

def checkout_config(real: Path) -> "Optional[list[tuple[str, str, Optional[str]]]]":
    """(scope, key, value) of the checkout *real*'s own config (scopes ``local`` and
    ``worktree``, includes followed), as written: no url rewrite applied; None when git
    cannot read it."""
    env = {k: v for k, v in os.environ.items()
           if k not in _DROP_ENV and not k.startswith("GIT_CONFIG")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C", GIT_OPTIONAL_LOCKS="0")
    try:
        r = subprocess.run(["git", "-C", str(real), "config", "--show-scope", "--includes",
                            "--list", "-z"], capture_output=True, timeout=GIT_TIMEOUT_S, env=env,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return [row for row in _scoped(r.stdout) if row[0] in ("local", "worktree")]


#: the keys a checkout's own config may hold when the person's deliver and readback
#: commands run git there (``checkout_refusal``): what ``git clone``, ``git worktree``,
#: Git LFS, ``git maintenance`` and a hook manager (Husky's ``core.hooksPath``, pinned
#: away by ``command_env``) write, none of which names a program to run or a place to send
#: to (a submodule's ``url`` names where that submodule is fetched from, never where this
#: repository is sent). Any other key (a credential helper, ``core.fsmonitor``, a proxy,
#: ``pushurl``, a url rewrite, ``receivepack``, a filter, a submodule's update command, ...)
#: stops the delivery; ``filter.lfs.*`` only with the values ``git lfs install --local``
#: writes (``_LFS_FILTER``).
#: keys of a checkout's own git config that would point the person's deliver and readback
#: commands at another program, destination, transport or credential: a checkout holding one
#: is not delivered from. Everything else a checkout ordinarily holds (gh's
#: ``remote.<r>.gh-resolved``, an editor's ``branch.<b>.vscode-*``, a fork's
#: ``remote.upstream.*``, ``push.*``, signing settings, ``http.postBuffer``) is inert for them.
#: ``core.hooksPath`` and ``core.fsmonitor``'s program are overridden for every command
#: (``command_env``), the first stays allowed (a hook manager writes it)
_CHECKOUT_REFUSED = re.compile(
    r"url\..+\.(insteadof|pushinsteadof)"
    r"|remote\.[^\n]+\.(pushurl|receivepack|uploadpack|proxy|vcs|mirror)"
    r"|core\.(sshcommand|fsmonitor|askpass|gitproxy|sshvariant)"
    r"|credential\..+|[^\n]+\.helper"
    r"|http\.(.+\.)?(proxy|proxyauthmethod|sslverify|sslcainfo|sslcapath|sslcert|sslkey|"
    r"sslcertpasswordprotected|sslbackend|extraheader|cookiefile|curloptresolve|emptyauth)"
    r"|(filter|diff|merge)\.[^\n]+\.(clean|smudge|process|command|textconv|driver)"
    r"|gpg\.(program|[^\n]+\.program)|include\.path|includeif\..+"
    r"|protocol\..+|ssh\..+|uploadpack\..+|transfer\.(fsckobjects|credentialsinurl)?"
    r"|remote\.pushdefault|branch\.[^\n]+\.pushremote|alias\..+")
#: remote and push-remote keys whose value must be ``origin`` (a push goes where they name)
_ORIGIN_ONLY = re.compile(r"branch\.[^\n]+\.remote")
#: the LFS filter as ``git lfs install --local`` writes it: the one filter a checkout may hold
_LFS_FILTER = {"filter.lfs.clean": "git-lfs clean -- %f", "filter.lfs.smudge": "git-lfs smudge -- %f",
               "filter.lfs.process": "git-lfs filter-process", "filter.lfs.required": "true"}


def checkout_refusal(real: Path, url: str) -> Optional[str]:
    """Why the person's deliver and readback commands may not run git in the checkout
    *real* now, or None. They read its own config, which anything that writes the checkout
    can change, so it must hold no key of ``_CHECKOUT_REFUSED``; ``remote.origin.url`` must
    be exactly *url* (the decided URL) and a branch's remote ``origin``. The first other
    entry is named ("the checkout's own git config has <key>"); a config git cannot read
    stops it too. Checked right before each command and right after it (a config changed
    while a command ran makes what it did untrusted)."""
    rows = checkout_config(real)
    if rows is None:
        return "the checkout's git config cannot be read"
    for _scope, key, value in rows:
        k = key.lower()
        if k in _LFS_FILTER:
            if value != _LFS_FILTER[k]:
                return f"the checkout's own git config has {key} {value}"
            continue
        if _CHECKOUT_REFUSED.fullmatch(k):
            return f"the checkout's own git config has {key}"
        if k == "remote.origin.url" and not same_url(value, url):
            return f"the checkout's own git config has {key} {value}, not {url}"
        if _ORIGIN_ONLY.fullmatch(k) and value != "origin":
            return f"the checkout's own git config has {key} {value}"
    return None


#: a credential helper key, plain or url-scoped (``credential.<url>.helper``)
_HELPER_KEY = re.compile(r"credential\.(?:.+\.)?helper")


def _last(rows: "list[tuple[str, Optional[str]]]", key: str) -> Optional[str]:
    vals = [v for k, v in rows if k.lower() == key]
    return vals[-1] if vals else None


#: program-naming keys pinned to the person's own value, else git's default program (for
#: ``gpg.ssh.defaultKeyCommand``, which git has none of, ``false``: no key); single-valued,
#: so the command-level entry, read last, wins over one the checkout adds
_PROGRAMS = (("gpg.program", "gpg"), ("gpg.ssh.program", "ssh-keygen"),
             ("gpg.x509.program", "gpgsm"), ("gpg.ssh.defaultkeycommand", "false"))


def command_env(base: dict, real: Path, local: bool = False) -> Optional[dict]:
    """*base* (the person's environment for their deliver and readback commands) with
    command-level entries (``GIT_CONFIG_COUNT``, read after every config file) for any git
    those commands run in the checkout *real*; None when the person's own config cannot be
    read there (then nothing runs: pinned to nothing, their credentials and ssh would be
    lost without a word).

    The person's own system and global config stay theirs (identity, rewrites, aliases,
    ``includeIf`` sections for this checkout: read there, ``_read_person``, at each command,
    never cached); the checkout's own config is held to ``checkout_refusal`` before and
    after each command. While a command runs, the checkout could still gain an entry. One
    that would run a program on a transport, reach the person's credential helpers, askpass
    or ssh, or sign is pinned here to the person's own, where git lets a later entry win:

    - ``core.hooksPath=/dev/null``, ``core.fsmonitor=false``;
    - the transports: ``protocol.ext.allow`` and ``protocol.git.allow`` never
      (``core.gitProxy`` only runs for ``git://``); ``protocol.file.allow`` never unless
      *local* (the decided URL is a local repository the person granted, which their
      commands may reach);
    - the credential helpers: an empty ``credential.helper`` (git's reset of the list read
      so far) and then the person's own, so a helper the checkout adds never runs;
    - ``core.askPass``: the person's own, else ``SSH_ASKPASS`` of their environment, else
      none;
    - ssh, in git's own order: their ``GIT_SSH_COMMAND``, else their ``core.sshCommand``,
      else their ``GIT_SSH`` (quoted), else ``ssh``, as ``GIT_SSH_COMMAND`` (which wins
      over any config);
    - the signing programs (``_PROGRAMS``; ``gpg.ssh.defaultKeyCommand`` is ``false`` when
      the person has none: a signature it would serve fails with git's own error).

    Not pinned (a known limit, git gives no later entry the last word on these): ``http.*``
    (proxies, TLS verification, CAs, client certificates; git applies the most specific URL
    match, so a url-scoped entry the checkout adds beats any command-level one), with which
    the person's credential for the host can reach a proxy; a diff or filter driver or an
    editor, with what selects it; a ``pushurl`` or url rule; for a local target, the
    ``uploadpack`` / ``receivepack`` program (git takes the first value read). Such an entry
    acts once, for the seconds a command runs; the check after the command refuses the
    delivery, names it and asks for the credentials it could reach to be rotated
    (core/ship_engine ``_ROTATE``)."""
    rows = _read_person(real)
    if rows is None:
        return None
    env = {k: v for k, v in base.items() if not k.startswith("GIT_CONFIG")}
    pairs: "list[tuple[str, str]]" = [
        ("core.hooksPath", "/dev/null"), ("core.fsmonitor", "false"),
        ("protocol.ext.allow", "never"), ("protocol.git.allow", "never")]
    if not local:
        pairs.append(("protocol.file.allow", "never"))
    pairs.append(("credential.helper", ""))
    pairs.extend((k, v or "") for k, v in rows if _HELPER_KEY.fullmatch(k.lower()))
    pairs.append(("core.askPass", _last(rows, "core.askpass") or env.get("SSH_ASKPASS", "")))
    pairs.extend((k, _last(rows, k) or default) for k, default in _PROGRAMS)
    if not env.get("GIT_SSH_COMMAND"):
        ssh = env.pop("GIT_SSH", None)
        env["GIT_SSH_COMMAND"] = _last(rows, "core.sshcommand") or (
            shlex.quote(ssh) if ssh else "ssh")
    env["GIT_CONFIG_COUNT"] = str(len(pairs))
    for i, (k, v) in enumerate(pairs):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = k, v
    return env


def _set_tracking(real: Path, ref: str, new: str, old: Optional[str], what: str) -> Optional[str]:
    """Set the checkout's tracking ref *ref* to *new* from *old* (None: it must not exist),
    with no hook of the checkout's; why not, or None."""
    from core import ship_ledger
    try:
        rc, _ = ship_ledger._git(real, "-c", "core.hooksPath=/dev/null", "update-ref",
                                 "-m", f"swarm-ship: {what}", ref, new, old or "", ok=(0, 1, 128))
    except ship_ledger.LedgerError as e:
        return str(e)
    return None if rc == 0 else f"{ref} moved in the checkout meanwhile; not set"


def pushed(real: Path, branch: str, sha: str) -> None:
    """After SHIP pushed *sha* to *branch*: the checkout's ``refs/remotes/origin/<branch>``
    is set to it, as git's own push to a named remote does (a push to a URL sets no
    tracking ref), so the next pass reads origin as it now is without a fetch. A ref the
    person's own fetch moved meanwhile is left as it is (the next pass fetches)."""
    from core import ship_ledger
    ref = f"refs/remotes/origin/{ship_ledger._check_branch(branch)}"
    try:
        before = ship_ledger._remote_tip(real, branch)
    except ship_ledger.LedgerError:
        return
    if before != sha:
        why = _set_tracking(real, ref, sha, before, "push")
        if why:
            logger.info("ship_git: %s's tracking ref not set after the push (%s)", real.name, why)
