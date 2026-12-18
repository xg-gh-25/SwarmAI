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

- **The git dir.** Each fetch and push runs as ``git --git-dir=<SHIP's own dir>`` with
  ``GIT_OBJECT_DIRECTORY`` the checkout's object store (``_objects``), so the commits it
  pushes are the checkout's and what it fetches lands where the pass reads it (the checks
  run on the checkout's own refs, ``refs/remotes/origin/<b>`` included). That dir is
  ``<ship ledger dir>/git/<repo key>`` (core/ship_ledger ``state_dir``, a control file
  location, core/protected_paths ``ship_ledger_rule``), built afresh before every use
  (``_fresh``): its ``HEAD``, an empty ref store and a ``config`` SwarmAI writes, nothing
  else (no hooks, ``info/``, ``commondir``, replace refs or grafts survive from before). An
  ``objects/info/alternates`` link was the reviewers' first shape; it would keep fetched
  objects out of the checkout, where every floor reads them, so the store itself is named.
  Writing the fetched objects there is what the person's own ``git fetch`` does.
- **The URL** is the one SHIP decided on (core/ship_policy ``ship_url``: on the Hive the
  work order's recorded URL; on the desktop the origin read once when the person granted,
  or pinned by the first pass of a grant given before it was recorded), handed to git as
  the remote itself (``push <url> <sha>:refs/heads/<b>``), never a remote name the
  checkout's config resolves. ``normalize_url`` is how two URLs are compared: scheme, user,
  host, port and path exactly (a key that drops scheme, port or user is not enough), and a
  URL carrying a password or token (any userinfo of an ``http(s)`` URL), a transport helper
  (``ext::``, ``<x>::``), a query or a fragment is none SHIP uses.
- **The config** git reads is SwarmAI's alone: ``GIT_CONFIG_NOSYSTEM=1``, a
  ``GIT_CONFIG_GLOBAL`` file SwarmAI writes (``_global_file``) and the git dir's own
  config above. It carries what pushing needs from the person's own setup, read at daemon
  start (``prime``) from their global config (and the credential helpers of the system
  config, where git installers put them, such as macOS's keychain and Git for Windows'
  manager), never from a repository: every ``credential.*`` entry, ``core.sshCommand``,
  ``http.proxy``, ``http.sslCAInfo`` and ``http.sslCAPath`` (``CARRIED``). No
  ``http.sslVerify``, and no ``url.*`` rewrite in git's config: the person's own global
  ``insteadOf`` / ``pushInsteadOf`` rules (an ``https://`` origin they push over ssh) are
  applied by SwarmAI to the decided URL (``rewritten``), so the URL git is handed is the
  one shown, and a repository's rules never apply. Their SSH config and keys are read by
  ssh itself from their home as before. A global config that exists but cannot be read at
  start is read again at the next use, never cached as empty. On the command line, which no config file overrides:
  ``core.hooksPath=/dev/null``, no gc or maintenance (the object store is the person's and
  the git dir's refs are not theirs), no commit-graph or multi-pack-index (files of the
  store a writer of it could make lie) and ``protocol.ext.allow=never``.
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
person set for the daemon), and so does a credential helper of the person's global config:
both are the person's, which an agent on this machine could also change (as it could their
shell profile). The object store is the checkout's: a planted object can only make the push
send a wrong pack, which the remote refuses, never send it elsewhere.

Public: ``normalize_url``, ``same_url``, ``usable_url``, ``rewritten``, ``prime``,
``persons_hooks``, ``run``, ``fetch``, ``pushed``,
``git_dir``, ``CARRIED``.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: the keys of the person's global config SHIP's git carries (lowercase, as git lists them),
#: besides every ``credential.*`` entry
CARRIED = ("core.sshcommand", "http.proxy", "http.sslcainfo", "http.sslcapath")
#: given on the command line of every SHIP fetch and push: no config file overrides them
_FIXED = ("core.hooksPath=/dev/null", "core.fsmonitor=false", "core.commitGraph=false",
          "core.multiPackIndex=false", "gc.auto=0", "maintenance.auto=false",
          "fetch.writeCommitGraph=false", "fetch.recurseSubmodules=false",
          "push.recurseSubmodules=no", "push.followTags=false", "push.gpgSign=false",
          "protocol.ext.allow=never", "core.quotepath=off")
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


def usable_url(url: object) -> Optional[str]:
    """*url* stripped when it is one SHIP fetches from and pushes to, else None."""
    return url.strip() if isinstance(url, str) and normalize_url(url) is not None else None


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


def _global_files() -> "list[Path]":
    """The person's global config files as git finds them (``~/.gitconfig`` and
    ``$XDG_CONFIG_HOME/git/config``, else ``~/.config/git/config``)."""
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return [Path(os.path.expanduser("~")) / ".gitconfig", Path(xdg) / "git" / "config"]


def _level(level: str, keep) -> "Optional[list[tuple[str, str]]]":
    """The entries of the person's *level* (``global`` / ``system``) config *keep* takes,
    in git's order, includes followed; [] when there is none; None when the global config
    exists and git could not read it now, or git did not answer at all (a timeout, it could
    not start): read again at the next use. A system config git exits with an error on
    reads as none (git's exit code does not tell it apart from an absent one)."""
    env = {k: v for k, v in os.environ.items()
           if (k not in _DROP_ENV or k == "XDG_CONFIG_HOME") and not k.startswith("GIT_CONFIG")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        r = subprocess.run(["git", "config", f"--{level}", "--includes", "--list", "-z"],
                           capture_output=True, timeout=GIT_TIMEOUT_S, env=env,
                           cwd=os.path.abspath(os.sep), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None                       # git did not answer: read again at the next use
    if r.returncode != 0:
        # git's own error: an absent file reads so too, so it is none unless the global
        # config is there (then read again at the next use)
        return None if level == "global" and any(f.is_file() for f in _global_files()) else []
    out = []
    for item in r.stdout.decode("utf-8", "replace").split("\0"):
        key, nl, value = item.partition("\n")
        if nl and key and keep(key):
            out.append((key, value))
    return out


def _carried(key: str) -> bool:
    k = key.lower()
    return k.startswith("credential.") or k in CARRIED or (
        k.startswith("url.") and k.endswith((".insteadof", ".pushinsteadof")))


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
    """Read once what SHIP's git carries from the person's own setup (module doc): the
    credential helpers of their system config, then every ``CARRIED`` entry of their
    global one. Called at daemon start; a later change of their global config is taken at
    the next start."""
    with _PERSON_LOCK:
        if _PERSON[0] is None:
            system = _level("system", lambda k: k.lower().startswith("credential.") or k.lower() == HOOKS_KEY)
            glob = _level("global", lambda k: _carried(k) or k.lower() == HOOKS_KEY)
            _HOOKS["tried"] = True
            if system is not None and glob is not None:
                # git's own precedence: the global value over the system one
                hooks = [v for k, v in [*system, *glob] if k.lower() == HOOKS_KEY]
                _HOOKS.update(value=hooks[-1] if hooks else None, known=True)
            got = tuple((k, v) for k, v in [*(system or []), *(glob or [])] if k.lower() != HOOKS_KEY)
            if system is None or glob is None:
                # a level that is there could not be read now: used as it is, and read
                # again at the next use
                logger.warning("ship_git: the person's git config could not be read; read "
                               "again at the next fetch or push")
                return got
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


def _entry_text(key: str, value: str) -> Optional[str]:
    section, dot, rest = key.partition(".")
    if not dot or not rest:
        return None
    sub, dot2, name = rest.rpartition(".")
    if not re.fullmatch(r"[A-Za-z0-9-]+", name) or not re.fullmatch(r"[A-Za-z0-9.-]+", section):
        return None
    head = f'[{section} "{sub.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"]' \
        if dot2 else f"[{section}]"
    return f"{head}\n\t{name} = {_quote(value)}\n"


def _root() -> Path:
    from core import ship_ledger
    d = ship_ledger.state_dir() / "git"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _global_file() -> Path:
    """SHIP's ``GIT_CONFIG_GLOBAL``, written again before every use from ``prime``."""
    lines = ["# written by SwarmAI's SHIP before each fetch and push; edits are replaced\n"]
    for key, value in prime():
        # a url rewrite is applied by SwarmAI itself (``rewritten``), never by git
        text = None if _rewrite_rule(key) else _entry_text(key, value)
        if text:
            lines.append(text)
    path = _root() / "gitconfig"
    _write(path, "".join(lines))
    return path


# ── the git dir ─────────────────────────────────────────────────────────────

def _objects(real: Path) -> "tuple[Path, str, Optional[Path]]":
    """The checkout *real*'s object store, object format and shallow file (None: not a
    shallow clone). LedgerError when git cannot name them."""
    from core import ship_ledger
    rc, out = ship_ledger._git(real, "rev-parse", "--git-common-dir", ok=(0,))
    common = (real / out.strip()).resolve()
    rc, fmt = ship_ledger._git(real, "rev-parse", "--show-object-format", ok=(0, 128, 129))
    fmt = fmt.strip() if rc == 0 and fmt.strip() in ("sha1", "sha256") else "sha1"
    objects = common / "objects"
    if not objects.is_dir():
        raise ship_ledger.LedgerError(f"{real.name} has no object store")
    shallow = common / "shallow"
    return objects, fmt, shallow if shallow.is_file() else None


def git_dir(real: Path) -> Path:
    """SHIP's own git dir for *real*'s repository key (module doc), not built."""
    from core import ship_ledger
    return _root() / ship_ledger.repo_key(real)


def _fresh(real: Path, fmt: str) -> Path:
    """Build SHIP's git dir for *real* afresh: whatever was there is removed first."""
    d = git_dir(real)
    if os.path.lexists(d):
        if d.is_symlink() or not d.is_dir():
            os.unlink(d)
        else:
            shutil.rmtree(d)
    for sub in ("objects", "refs/heads", "refs/tags", "refs/remotes"):
        (d / sub).mkdir(parents=True)
    _write(d / "HEAD", "ref: refs/heads/main\n")
    cfg = ("[core]\n\trepositoryformatversion = 1\n\tbare = true\n"
           "[extensions]\n\tobjectformat = sha256\n") if fmt == "sha256" else \
        "[core]\n\trepositoryformatversion = 0\n\tbare = true\n"
    _write(d / "config", cfg)
    return d


def _env(objects: Path, shallow: Optional[Path] = None) -> dict:
    env = _neutral_env()
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(_global_file()),
               GIT_OBJECT_DIRECTORY=str(objects), GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0")
    if shallow is not None:
        # a shallow clone's history ends where its shallow file says (git's own run in the
        # checkout read it there): history, never where a push goes
        env["GIT_SHALLOW_FILE"] = str(shallow)
    return env


def _exec(d: Path, env: dict, args: "list[str]", timeout: float,
          stdout=None) -> "tuple[Optional[int], str, str]":
    from core import ci_reader
    argv = ["git", f"--git-dir={d}", *[w for kv in _FIXED for w in ("-c", kv)], *args]
    try:
        p = ci_reader._bounded(argv, timeout=timeout, env=env, cwd=str(d), stdout=stdout)
    except subprocess.TimeoutExpired:
        logger.warning("ship_git: git %s timed out after %ss", args[0], timeout)
        return None, "", "timed out"
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", type(e).__name__
    out = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else ""
    return p.returncode, out, (p.stderr or b"").decode("utf-8", "replace")


def _prepared(real: Path) -> "tuple[Path, dict]":
    objects, fmt, shallow = _objects(real)
    return _fresh(real, fmt), _env(objects, shallow)


def run(real: Path, args: "list[str]", timeout: float, *, stdout=None) -> "tuple[Optional[int], str]":
    """Run ``git <args>`` for the checkout *real* in SHIP's own git dir (module doc),
    bounded (the process group is killed at *timeout*); (exit code or None when it timed
    out or could not start, stderr). *args* name the URL themselves (``push_argv``,
    ``fetch_argv`` of core/ship_engine)."""
    from core import ship_ledger
    try:
        d, env = _prepared(real)
    except (OSError, ship_ledger.LedgerError) as e:
        logger.warning("ship_git: SHIP's git dir for %s could not be made (%s)", real.name, e)
        return None, "SHIP's git dir could not be made"
    rc, _out, err = _exec(d, env, args, timeout, stdout=stdout)
    return rc, err


def fetch(real: Path, branch: str, args: "list[str]", timeout: float) -> "tuple[Optional[int], str]":
    """Floor 2's fetch for the checkout *real*: *args* (core/ship_engine ``fetch_argv``,
    into ``refs/remotes/origin/<branch>`` with no ``+``) run in SHIP's own git dir, whose
    tracking ref is first set to the checkout's (so a rewritten origin is refused as before:
    not a fast-forward); then the checkout's ``refs/remotes/origin/<branch>`` is set to
    what was fetched (from the value it had: a ref the person's own fetch moved meanwhile
    is left as it is and the fetch reported failed). No hook runs in the checkout. (exit
    code or None, stderr), as ``run``."""
    from core import ship_ledger
    ref = f"refs/remotes/origin/{ship_ledger._check_branch(branch)}"
    try:
        d, env = _prepared(real)
        before = ship_ledger._remote_tip(real, branch)
    except (OSError, ship_ledger.LedgerError) as e:
        logger.warning("ship_git: SHIP's git dir for %s could not be made (%s)", real.name, e)
        return None, "SHIP's git dir could not be made"
    if before is not None:
        rc, _o, err = _exec(d, env, ["update-ref", ref, before], GIT_TIMEOUT_S)
        if rc != 0:
            return rc, err
    rc, _o, err = _exec(d, env, args, timeout)
    if rc != 0:
        return rc, err
    rc2, out, err2 = _exec(d, env, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                           GIT_TIMEOUT_S)
    tip = out.strip()
    if rc2 != 0 or not _SHA.fullmatch(tip):
        return 1, err2 or "the fetched tip could not be read"
    if tip == before:
        return 0, err
    why = _set_tracking(real, ref, tip, before, "fetch")
    return (0, err) if why is None else (1, why)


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
