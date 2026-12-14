"""worktree_base — where run worktrees and session worktrees live (design
docs/design/2026-12-14-build-workspace-provider.md §4.2).

The app data dir (``~/.swarm-ai`` by default) is a hidden folder, and a git repository
anywhere below a hidden folder is skipped whole by some tools (pyrefly checks no file of
it, and can pass with "0 files, 0 errors"). So the worktrees live under a base folder of
their own, the ``worktree_base`` setting (default ``~/SwarmAI``): run worktrees under
``<base>/worktrees``, session worktrees under ``<base>/session-worktrees``.

The base in effect is the one a pointer file names, ``<app data>/worktree-base``;
without a pointer it is the app data dir itself (the location before this setting
existed). ``run_root()`` and ``session_root()`` read it, so every reader that derives a
path from ``run_worktree.wt_root()`` or ``scripts/session_worktree.root()`` follows it
without a change of its own.

The pointer moves only at daemon start (``switch_at_start``), and only when the base the
setting names differs from the one in effect, passes ``refusal``, and neither root in
effect holds a run dir or a session worktree (``occupants``). So a setting changed while
worktrees exist, a hand edit of ``config.json``, or a session worktree nobody removed never
makes an existing worktree vanish from the readers: the new base takes effect at the first
start after the old roots are empty. A new install has none and switches at its first
start. The check and the pointer write are not one atomic step against a CLI process that
makes a worktree in the same instant of a daemon start; that window is accepted.

``SWARM_WORKTREE_ROOT`` / ``SWARM_SESSION_WORKTREE_ROOT`` (tests, other installs) still
win over the pointer in ``run_worktree.wt_root`` / ``session_worktree.root``.

Public: ``CONFIG_KEY``, ``DEFAULT``, ``ROOT_MARKER``, ``pointer_file()``, ``effective_base()``,
``run_root()``, ``session_root()``, ``refusal(value)``, ``occupants()``,
``switch_at_start(value)``, ``status(value)``.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CONFIG_KEY = "worktree_base"
DEFAULT = "~/SwarmAI"
POINTER_NAME = "worktree-base"
RUN_DIR = "worktrees"
SESSION_DIR = "session-worktrees"
#: the file SwarmAI puts in each root it makes: a root holding other things is not taken
#: (the run root's sweep quarantines every entry that is not a run's)
ROOT_MARKER = ".swarmai-worktree-root"
_RUN_ID_RE = re.compile(r"^run_[A-Za-z0-9_]{1,64}$")     # = run_worktree.RUN_ID_RE


def _data_dir() -> Path:
    from config import get_app_data_dir
    return Path(os.path.realpath(str(get_app_data_dir())))


def pointer_file() -> Path:
    return _data_dir() / POINTER_NAME


#: (pointer path, its stat signature) -> the base it names; read again when the file changes
_CACHE: "dict[str, tuple[tuple, Optional[Path]]]" = {}
_WARNED: "set[tuple]" = set()


def effective_base() -> Optional[Path]:
    """The base the pointer names, or None: no pointer, or one naming a base ``refusal``
    refuses (the pointer is a file in the app data dir, which sessions can write, so what
    it names is held to the same rules as the setting). The app data dir is then the
    base, as before the setting existed."""
    p = pointer_file()
    try:
        st = os.stat(p)
    except OSError:
        return None
    sig = (st.st_ino, st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(str(p))
    if hit is not None and hit[0] == sig:
        return hit[1]
    try:
        text = p.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    why = refusal(text, require_exists=False) if text and "\n" not in text \
        else "it names no path"
    if why is not None:   # not kept: judged again at the next call
        if (str(p), sig) not in _WARNED:
            _WARNED.add((str(p), sig))
            logger.warning("%s is not used (%s); worktrees stay in the app data dir", p, why)
        return None
    base = Path(text)
    _CACHE.clear()
    _CACHE[str(p)] = (sig, base)
    return base


def _root(sub: str) -> Path:
    """``<base>/<sub>``, judged at every call (the base is cached, the folders on its way
    are not): it must resolve to itself, so no link anywhere on the path (the base swapped
    for a link after it was accepted, or the root made a link) leads the sweep or a
    session's write roots into another folder. The pointer holds a resolved path
    (``switch_at_start``), so a real base always passes. Otherwise the app data dir's."""
    base = effective_base()
    if base is not None:
        root = base / sub
        if os.path.realpath(str(root)) == str(root):
            return root
        logger.warning("%s does not resolve to itself (a link on its path); worktrees stay "
                       "in the app data dir", root)
    return _data_dir() / sub


def run_root() -> Path:
    """``<base>/worktrees``: where pipeline-run worktrees live (env overrides aside); the
    app data dir's when a link lies on that path (``_root``)."""
    return _root(RUN_DIR)


def session_root() -> Path:
    """``<base>/session-worktrees``: where native session worktrees live."""
    return _root(SESSION_DIR)


def _expand(value: str) -> str:
    return os.path.normpath(os.path.expanduser(value.strip()))


def _is_default(value: str) -> bool:
    return not value.strip() or _expand(value) == _expand(DEFAULT)


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _hidden_part(path: str) -> Optional[str]:
    parts = Path(path).parts[1:]                      # the anchor ("/", "C:\\") is no folder
    return next((part for part in parts if part.startswith(".")), None)


def _real(path: str) -> str:
    """*path* with every existing leading part resolved (the rest kept as written)."""
    existing, rest = path, []
    while not os.path.exists(existing):
        parent = os.path.dirname(existing)
        if parent == existing:
            break
        rest.insert(0, os.path.basename(existing))
        existing = parent
    return os.path.join(os.path.realpath(existing), *rest) if rest else os.path.realpath(existing)


def _in_git_repo(real: str) -> Optional[str]:
    """The folder holding a ``.git`` at or above *real* (a git repository's top), or None."""
    cur = real
    while True:
        if os.path.lexists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _roots_problem(real: str) -> Optional[str]:
    """Why the roots under the base *real* cannot be SwarmAI's: one is a link or not a
    folder, or holds entries but not ``ROOT_MARKER`` (it was not made by SwarmAI, and the
    sweep would move its entries into quarantine). None: missing, empty or SwarmAI's."""
    for sub in (RUN_DIR, SESSION_DIR):
        p = os.path.join(real, sub)
        if os.path.islink(p):
            return f"{p} is a link"
        if not os.path.lexists(p):
            continue
        if not os.path.isdir(p):
            return f"{p} is not a folder"
        try:
            entries = os.listdir(p)
        except OSError:
            return f"{p} cannot be read"
        if entries and ROOT_MARKER not in entries:
            return f"{p} already holds files SwarmAI did not put there"
    return None


def refusal(value: str, *, require_exists: bool = True) -> Optional[str]:
    """Why *value* cannot be the worktree base (None: it can). The rules (§4.2): an
    absolute path (``~`` expanded), no folder on it hidden (a name starting with ``.``),
    no whitespace or control character; not inside a git repository, the SwarmWS or the
    app data dir (judged on the resolved path too, so a link into one is refused); the
    default ``~/SwarmAI`` may be missing (the product creates it), a base of the person's
    own choosing must already exist as a folder (its volume mounted; not judged with
    *require_exists* False, the pointer's check: an unmounted volume is not a reason to
    move the worktrees). Its ``worktrees`` and ``session-worktrees`` must be missing, empty
    or SwarmAI's own (``_roots_problem``)."""
    if not isinstance(value, str):
        return "the worktree base is a path"
    raw = value.strip() or DEFAULT
    path = _expand(raw)
    if not os.path.isabs(path):
        return "the worktree base must be an absolute path"
    real = _real(path)
    for candidate in (path, real):          # as written, and where a link leads
        if any(ch.isspace() or not ch.isprintable() for ch in candidate):
            return "the worktree base may not contain spaces or control characters"
        hidden = _hidden_part(candidate)
        if hidden:
            return (f"the worktree base may not lie in a hidden folder ({hidden}): tools skip "
                    "a repository below one")
    from config import get_swarmws
    guarded = {"the SwarmWS": os.path.realpath(str(get_swarmws())),
               "the app data folder": str(_data_dir())}
    for what, root in guarded.items():
        if _under(real, root):
            return f"the worktree base may not lie inside {what} ({root})"
    repo = _in_git_repo(real)
    if repo:
        return f"the worktree base may not lie inside a git repository ({repo})"
    if os.path.isdir(real):
        return _roots_problem(real)
    if os.path.lexists(real):
        return f"{path} is not a folder"
    if not require_exists:
        return None
    if _is_default(raw):
        return None if os.path.isdir(os.path.dirname(real)) else \
            f"the folder that holds {path} does not exist"
    return f"{path} does not exist; create the folder first (its volume must be mounted)"


def occupants() -> list[str]:
    """What the roots in effect still hold: each run dir (``<root>/<run id>``) and each
    session worktree (``<root>/<name>/<repo>``), as paths. Quarantine and other dot
    entries do not count."""
    out: list[str] = []
    root = run_root()
    try:
        out += [str(d) for d in sorted(root.iterdir())
                if _RUN_ID_RE.fullmatch(d.name) and (d.is_dir() or d.is_symlink())]
    except OSError:
        pass
    root = session_root()
    try:
        for name in sorted(root.iterdir()):
            if name.name.startswith(".") or not name.is_dir():
                continue
            out += [str(w) for w in sorted(name.iterdir()) if not w.name.startswith(".")]
    except OSError:
        pass
    return out


def _write_pointer(base: Path) -> None:
    p = pointer_file()
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(str(base) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _configured(value: "str | None") -> str:
    if value is None:
        try:
            from core.app_config_manager import AppConfigManager
            value = AppConfigManager.instance().get(CONFIG_KEY, DEFAULT)
        except Exception as exc:  # noqa: BLE001 — an unreadable config: the default
            logger.warning("%s not read from the app config (%s); the default is used",
                           CONFIG_KEY, exc)
            value = DEFAULT
    return (value if isinstance(value, str) else DEFAULT).strip() or DEFAULT


def switch_at_start(value: "str | None" = None) -> dict:
    """At daemon start: move the pointer to the base the setting names (*value*, default the
    app config's ``worktree_base``) when it differs from the base in effect, passes
    ``refusal`` and the roots in effect hold nothing (``occupants``). Creates the default
    base when it is missing, and both roots of the base in effect. Returns ``status``."""
    configured = _configured(value)
    current = _in_effect()
    target = Path(_real(_expand(configured)))
    if current is not None and str(current) == str(target):
        _make_roots(current)
        return status(configured)
    why = refusal(configured)
    if why is None and not occupants():
        try:
            # makes the default base too (refusal lets only the default be missing)
            for sub in (RUN_DIR, SESSION_DIR):
                (target / sub).mkdir(parents=True, exist_ok=True)
                (target / sub / ROOT_MARKER).touch()
            _write_pointer(Path(os.path.realpath(str(target))))
            logger.info("worktree base is now %s", target)
        except OSError as exc:
            logger.warning("worktree base %s not taken: %s", target, exc)
    elif why:
        logger.warning("worktree base %s not taken: %s", configured, why)
    return status(configured)


def _in_effect() -> Optional[Path]:
    """The pointer's base when it resolves to itself (no link on its path), else None:
    ``_root`` does not use a base with a link on its path, so neither does anything else."""
    base = effective_base()
    return base if base is not None and _resolves(base) else None


def _resolves(path: Path) -> bool:
    return os.path.realpath(str(path)) == str(path)


def _make_roots(base: Path) -> None:
    for sub in (RUN_DIR, SESSION_DIR):
        if not _resolves(base / sub):
            continue                       # a link on its path: never followed (``_root``)
        try:
            (base / sub).mkdir(parents=True, exist_ok=True)
            (base / sub / ROOT_MARKER).touch()
        except OSError as exc:
            logger.warning("cannot create %s: %s", base / sub, exc)


def status(value: "str | None" = None) -> dict:
    """What the settings page shows: the base the setting names, the roots in effect, and
    while the two differ why: the setting's ``problem`` (``refusal``), or the worktrees that
    keep the old roots (``pending``, which must be removed first)."""
    configured = _configured(value)
    named = effective_base()
    current = _in_effect()
    effective = str(current) if current is not None else str(_data_dir())
    target = _real(_expand(configured))
    active = current is not None and str(current) == target
    out = {"configured": configured, "effective": effective,
           "run_root": str(run_root()), "session_root": str(session_root()),
           "active": active, "problem": None, "pending": []}
    if not active:
        out["problem"] = refusal(configured) or (
            f"{named} does not resolve to itself (a link on its path), so worktrees stay in "
            "the app data folder" if named is not None and current is None else None)
        out["pending"] = occupants()
    return out
