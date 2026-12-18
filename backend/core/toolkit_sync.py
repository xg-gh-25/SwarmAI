"""toolkit_sync — the person's internal toolkit, synced whole to an SSH machine Hive that
reaches the private network (designs 2026-12-14-build-workspace-on-ssh-hives §2.2 and
2026-12-18-ssh-hive-parity G2/G3, docs/design).

A dispatched task on an internal repository runs on the person's SSH machine Hive inside
their network (core/carriers/ssh), and that machine is the person's remote desktop: it gets
what the person's own daemon has from the toolkit (core/internal_toolkit). The Brain package
cannot carry it: it carries only a Brain's own files and writes each one 0644
(core/brain_sync). So the toolkit travels as a sync unit of its own, with its own digest
and its own install record:

- **What travels** (``collect``): every regular file of the toolkit directory (its
  manifest, ``code-host-profiles/*.yaml``, every ``bin/`` program, ``skills/``, ``gates/``,
  ``terms.txt``, the MCP declaration table ``mcp-declarations.json``, core/mcp_declarations),
  read through their resolved paths; a hidden file or directory (``.git``), byte caches and a
  name that is not a plain relative path stay home. Each code host profile travels with its
  ``delivery`` (SHIP delivers on such a Hive under the person's synced grants,
  core/ship_policy); an older profile's retired ``inplace_markers`` (the layout of the
  person's own machine) are left out of the copy. Profile files are 0644; any other file
  keeps whether it is executable (0755 or 0644), and every file a profile's ``workspace``
  command lines name is 0755. A program a profile's command lines name whose name does not
  travel stops the package (it would not run there).
- **The digest** (``digest``): sha256 over the sorted (path, mode, sha256(bytes)), so a
  changed file, a new one or a program that became executable is a new digest, however it
  is packed.
- **Who receives it** (``sync``, the Host): only a Hive this Host's own record says is an
  SSH machine whose settings say ``reaches_private: true`` (core/brain_sync_host
  ``receives_internal``, the rule the internal toolchain skills follow); an EC2 Hive,
  Elastic Workers, a record that says nothing or cannot be read: nothing is sent (fail
  closed). It is pushed when the Hive's recorded digest differs (``GET`` first), once per
  dispatch. A failure never stops the dispatch: the task's checks then say they had no
  build dir (scripts/task_checks ``no_build_dir``).
- **An older Hive** (its ``GET /api/hive/toolkit`` reports no ``max_members``) gets what it
  always got, the providers only (``collect`` *providers_only*), within its old limit.
- **Verified in memory**: the daemon keeps the hash of each file it installed in its own
  memory (``intact``); a copy changed on the Hive, or installed before a restart, reports no
  digest (the Host sends it again) and SHIP reads no delivery from it (core/ship_policy).
  Nor does it while the config names another toolkit directory than the one installed into
  (``internal_toolkit_dir``: the profiles would be read from there, which nobody verified).
  A delivery program is read again right before it starts (``verified_program``,
  core/ship_engine), so a copy changed after the last check of the whole copy does not run
  as the toolkit's. Known limit: the program is then started by its path, so a write that
  lands between that read and the start (a race of milliseconds by something that can
  write the version directory, which ``toolkit_rules`` deny to the Hive's sessions) is not
  seen. Running a private copy of the verified bytes instead would close it, but breaks a
  toolkit program that finds its own files next to itself.
- **Install** (``install``, the Hive, ``PUT /api/hive/toolkit``): only on a Hive that is an
  SSH machine itself (core/hive_ssh_mode). Into ``<app data>/internal``, the default of
  ``core.internal_toolkit.toolkit_dir()``; a Hive whose config names another toolkit
  directory is refused. A directory there that is not SwarmAI's (no ``MARKER`` in the
  version a link of SwarmAI's points to: a toolkit the person installed themselves) is
  never overwritten (409, said). A new version is written whole into
  ``<app data>/toolkit-versions/<digest>-<n>/`` (files created exclusively, never through a
  link, the marker last), then ``<app data>/internal`` is pointed at it by replacing a
  symlink in one step (``os.replace``), so a reader, a provider the sweep runs among them,
  sees the old version or the new one, each whole. The version before stays (a provider
  started from it finishes), older ones are removed. One install at a time (a file lock).
  The installed toolkit is read-only for the Hive's agents as on the Host
  (core/protected_paths ``toolkit_rules`` cover the link and the version it names).

The toolkit is the person's own code: a provider on the Hive runs as the same user as the
Hive's agent, which could change that directory anyway (no permission is added); it gets
only ``PATH``, ``HOME`` and ``LANG`` of the daemon's environment (core/build_workspace
``_provider_env``). Nothing of it is ever part of the Hive's image or the release package:
it reaches the machine only through this sync, into the Hive's data directory.

Public: ``MARKER``, ``ToolkitError``, ``collect``, ``digest``, ``pack``, ``unpack``,
``install``, ``state``, ``sync``, ``intact``, ``verified_program``.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import os
import re
import shlex
import shutil
import tarfile
import time
import zlib
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

MARKER = ".swarmai-toolkit.json"
VERSIONS = "toolkit-versions"
PROFILES = "code-host-profiles"
MAX_PACKAGE_BYTES = 20 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 5000
#: what a Hive older than the whole-toolkit sync takes (it reports no ``max_members``)
OLD_MAX_MEMBERS = 500
SYNC_TIMEOUT_S = 120.0
_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]{0,127}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ToolkitError(ValueError):
    """The toolkit cannot be packed or installed; ``status`` is the HTTP answer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ── what travels ─────────────────────────────────────────────────────────────
def _plain_rel(rel: str) -> bool:
    parts = rel.split("/")
    return 0 < len(parts) <= 8 and all(_PART.fullmatch(p) for p in parts) and rel != MARKER


def _hive_profiles(raw: bytes, name: str, keep_delivery: bool = True) -> bytes:
    """A profile file as it travels: each profile without the retired ``inplace_markers``
    (module doc), everything else, its ``delivery`` included, as written; without its
    ``delivery`` too for an older Hive (``collect`` *providers_only*), which could not load
    a profile whose delivery program it does not get."""
    import yaml
    try:
        doc = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ToolkitError(f"{PROFILES}/{name} cannot be read: {type(exc).__name__}") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("profiles"), list):
        raise ToolkitError(f"{PROFILES}/{name} has no profiles list")
    drop = ("inplace_markers",) if keep_delivery else ("inplace_markers", "delivery")
    doc = {**doc, "profiles": [{k: v for k, v in p.items() if k not in drop}
                               if isinstance(p, dict) else p for p in doc["profiles"]]}
    return yaml.safe_dump(doc, sort_keys=True, allow_unicode=True).encode("utf-8")


def _command_files(root: str, line: str) -> list[str]:
    """The toolkit-relative paths of the files the (resolved) command *line* names inside
    the toolkit at *root* (its realpath): its first word, and any later word that is a
    relative path naming a file there (the provider runs from the toolkit directory)."""
    words = shlex.split(line)
    out = []
    for i, w in enumerate(words):
        if i == 0 and os.path.isabs(w):
            target = os.path.realpath(w)
        elif i > 0 and "/" in w and not os.path.isabs(w) and not w.startswith("-"):
            target = os.path.realpath(os.path.join(root, w))
        else:
            continue
        if target.startswith(root.rstrip(os.sep) + os.sep) and os.path.isfile(target):
            out.append(os.path.relpath(target, root).replace(os.sep, "/"))
    return out


#: parts of the toolkit that stay home: byte caches (a hidden name stays home too)
_SKIP_PARTS = frozenset({"__pycache__", "node_modules"})


def _toolkit_files(root: str) -> "tuple[list[str], int]":
    """The toolkit-relative paths of every regular file below *root* (its realpath) that
    travels (module doc), sorted, and how many files stayed home for their name. A link is
    followed only when it resolves to a regular file inside the toolkit."""
    out: list[str] = []
    skipped = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith(".") and d not in _SKIP_PARTS
                             and not os.path.islink(os.path.join(dirpath, d)))
        for f in sorted(filenames):
            if f.startswith(".") or f.endswith((".pyc", ".pyo")):
                continue
            rel = f"{rel_dir}/{f}" if rel_dir else f
            full = os.path.join(dirpath, f)
            target = os.path.realpath(full)
            if not target.startswith(root.rstrip(os.sep) + os.sep) or not os.path.isfile(target):
                skipped += 1
                continue
            if not _plain_rel(rel) or (rel.startswith(PROFILES + "/") and
                                       not (rel.count("/") == 1 and rel.endswith(".yaml"))):
                skipped += 1
                continue
            out.append(rel)
    return out, skipped


def collect(providers_only: bool = False) -> Optional[dict[str, tuple[bytes, int]]]:
    """``{path: (bytes, mode)}`` of the sync unit (module doc), or None when this machine
    has no toolkit (a toolkit without code host profiles travels too: its skills, gates,
    terms and declarations). Raises ToolkitError when its profiles cannot be read (a
    profile file the product refuses: nothing travels until it is fixed), or when a
    program a profile's command lines name has a name that does not travel. With
    *providers_only*, what an older Hive takes (one that does not report ``max_members``,
    ``state``): the profiles without their delivery and the files their ``workspace``
    command lines name, as that Hive's version expects."""
    from core import code_host_profiles as chp
    from core.internal_toolkit import toolkit_dir
    tk = toolkit_dir()
    if not tk.is_dir():
        return None
    root = os.path.realpath(str(tk))
    try:
        profiles = chp.load_profiles() if (tk / PROFILES).is_dir() else []
    except chp.ProfileError as exc:
        raise ToolkitError(f"the toolkit's profiles cannot be used: {exc}") from None
    rels, skipped = _toolkit_files(root)
    if providers_only:
        rels = [r for r in rels if r.startswith(PROFILES + "/")]
        skipped = 0
    files: dict[str, tuple[bytes, int]] = {}
    for rel in rels:
        path = Path(root, rel)
        if rel.startswith(PROFILES + "/"):
            files[rel] = (_hive_profiles(path.read_bytes(), rel.split("/", 1)[1],
                                         keep_delivery=not providers_only), 0o644)
        else:
            files[rel] = (path.read_bytes(), 0o755 if os.stat(path).st_mode & 0o111 else 0o644)
        if sum(len(b) for b, _m in files.values()) > MAX_UNPACKED_BYTES:
            raise ToolkitError("the toolkit is larger than a Hive accepts", 413)
        if len(files) > MAX_MEMBERS:
            raise ToolkitError("the toolkit has more files than a Hive accepts", 413)
    for p in profiles:
        if p.workspace is None or any(p is q for q in chp.PUBLIC_PROFILES):
            continue
        for _what, line in p.workspace.lines():
            for rel in _command_files(root, line):
                if not _plain_rel(rel):
                    raise ToolkitError(f"the provider's file {rel[:80]!r} has a name that does not travel")
                files[rel] = (Path(root, rel).read_bytes(), 0o755)
    if skipped:
        logger.info("toolkit sync: %d file(s) of the toolkit stay home (not a plain name, "
                    "or a link that leaves it)", skipped)
    return files


def digest(files: dict[str, tuple[bytes, int]]) -> str:
    rows = [[rel, oct(mode), hashlib.sha256(body).hexdigest()] for rel, (body, mode) in sorted(files.items())]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


def pack(files: dict[str, tuple[bytes, int]]) -> bytes:
    """A deterministic tar.gz of *files* (sorted, no times or owners; the mode kept)."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for rel in sorted(files):
                body, mode = files[rel]
                info = tarfile.TarInfo(rel)
                info.size, info.mtime, info.mode = len(body), 0, mode
                tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def unpack(data: bytes, want: str) -> dict[str, tuple[bytes, int]]:
    """The files of a package (Hive side) after every check: size, regular files only,
    plain relative names, profile files only as ``code-host-profiles/<name>.yaml``, and
    the digest *want*. Raises ToolkitError."""
    if not _HEX64.fullmatch(want or ""):
        raise ToolkitError("the package names no digest")
    if len(data) > MAX_PACKAGE_BYTES:
        raise ToolkitError("the package is larger than 20 MB", 413)
    try:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = d.decompress(data, MAX_UNPACKED_BYTES + MAX_MEMBERS * 1536)
        if d.unconsumed_tail or not d.eof:
            raise ToolkitError("the package unpacks to more than a Hive accepts", 413)
    except zlib.error:
        raise ToolkitError("the package is not a tar.gz") from None
    files: dict[str, tuple[bytes, int]] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
            for i, m in enumerate(tar):
                if i >= MAX_MEMBERS:
                    raise ToolkitError("the package has too many files", 413)
                rel = m.name
                if not m.isreg() or not _plain_rel(rel) or rel in files \
                        or (rel.startswith(PROFILES + "/") and not (rel.count("/") == 1 and rel.endswith(".yaml"))):
                    raise ToolkitError(f"the package has a member that is not accepted: {rel[:120]!r}")
                f = tar.extractfile(m)
                body = f.read() if f is not None else b""
                if len(body) != m.size:
                    raise ToolkitError(f"the package member {rel!r} is malformed")
                files[rel] = (body, 0o755 if m.mode & 0o111 and not rel.startswith(PROFILES + "/") else 0o644)
    except (tarfile.TarError, EOFError, OSError, gzip.BadGzipFile, zlib.error):
        raise ToolkitError("the package is not a tar.gz") from None
    if digest(files) != want:
        raise ToolkitError("the package does not match its digest")
    return files


# ── Hive: install ────────────────────────────────────────────────────────────
def _data_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def _target() -> Path:
    from core.internal_toolkit import DEFAULT_NAME
    return _data_dir() / DEFAULT_NAME


def _store() -> Path:
    return _data_dir() / VERSIONS


def _ours(target: Path) -> Optional[Path]:
    """The version dir *target* points to when it is SwarmAI's: a link into the versions
    store (where only this module writes; its version holds the marker); else None
    (absent, a directory or a link the person made: their own toolkit)."""
    if not target.is_symlink():
        return None
    real = Path(os.path.realpath(str(target)))
    store = Path(os.path.realpath(str(_store())))
    return real if real.parent == store else None


def _refusal() -> Optional[str]:
    """Why this daemon does not take a toolkit (None: it does)."""
    from core import hive_ssh_mode
    from core.internal_toolkit import toolkit_dir
    if not hive_ssh_mode.active():
        return "only an SSH machine Hive takes the toolkit"
    if os.path.abspath(str(toolkit_dir())) != os.path.abspath(str(_target())):
        return "this Hive's config names another toolkit directory; it is not replaced"
    t = _target()
    if os.path.lexists(t) and _ours(t) is None:
        return "this Hive has a toolkit SwarmAI did not install; it is not overwritten"
    return None


#: what this daemon installed: version dir (realpath) -> {file: sha256}, and its digest. In
#: memory only, never on disk (as core/host_sync's): a toolkit copy changed on the Hive (a
#: profile's delivery command, a ``bin/`` program) is not the one installed, so SHIP takes
#: no delivery from it (core/ship_policy) and the Host's next sync sends it again
_VERIFIED: dict[str, dict[str, str]] = {}
_VERIFIED_DIGEST: dict[str, str] = {}
_INTACT: dict[str, tuple[tuple, bool]] = {}


def _intact(real: Path) -> bool:
    want = _VERIFIED.get(str(real))
    if not want:
        return False
    try:
        paths = sorted(p for p in real.rglob("*") if p.is_file() or p.is_symlink())
        sig = tuple((str(p), (st := p.lstat()).st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
                    for p in paths)
        hit = _INTACT.get(str(real))
        if hit is not None and hit[0] == sig:
            return hit[1]
        have = {str(p.relative_to(real)).replace(os.sep, "/") for p in paths} - {MARKER}
        ok = have == set(want) and all(
            not (real / rel).is_symlink() and hashlib.sha256((real / rel).read_bytes()).hexdigest() == h
            for rel, h in want.items())
    except OSError:
        return False
    _INTACT[str(real)] = (sig, ok)
    return ok


def intact() -> bool:
    """The toolkit SwarmAI installed here is the copy this daemon installed, byte for byte
    (and installed since it started), and it is the toolkit this daemon reads: the
    directory delivery profiles come from (``core.internal_toolkit.toolkit_dir()``, the
    config's ``internal_toolkit_dir``) is the one installed into (``_refusal`` is None). A
    config naming another directory is a toolkit nobody verified, whatever the installed
    copy holds. False with none installed by sync."""
    if _refusal() is not None:
        return False
    real = _ours(_target())
    return real is not None and _intact(real)


def verified_program(program: str) -> bool:
    """Whether *program*, the first word of a toolkit command line (core/code_host_profiles
    resolves a toolkit-relative one to its absolute path), may run as the toolkit's now: one
    inside the installed copy is a file of it (not a link) whose bytes, read now, hash as
    installed; one inside another version of the store never; one outside the toolkit (an
    absolute path elsewhere, a program on PATH) is not the toolkit's and is used as the
    profile names it. Called right before a delivery command starts (core/ship_engine)."""
    real = _ours(_target())
    if real is None or _refusal() is not None or not isinstance(program, str) or not program:
        return False
    if not os.path.isabs(program):
        return True
    root = str(real).rstrip(os.sep) + os.sep
    store = os.path.realpath(str(_store())).rstrip(os.sep) + os.sep
    p = os.path.abspath(program)
    link = os.path.abspath(str(_target())).rstrip(os.sep) + os.sep
    if p.startswith(link):                 # through ``<app data>/internal``
        p = root + p[len(link):]
    if not p.startswith(root):
        # elsewhere, and not leading into the toolkit through a link either
        rp = os.path.realpath(p)
        return not (rp.startswith(root) or rp.startswith(store) or p.startswith(store))
    rel = p[len(root):].replace(os.sep, "/")
    want = (_VERIFIED.get(str(real)) or {}).get(rel)
    try:
        return (want is not None and os.path.realpath(p) == p
                and hashlib.sha256(Path(p).read_bytes()).hexdigest() == want)
    except OSError:
        return False


def state() -> dict[str, Any]:
    """``{"accepts", "digest", "installed_at", "reason", "max_members"}``: whether this daemon
    takes a toolkit, the one this daemon installed (its digest from memory, and only while
    the copy is intact: else None, so the Host sends it again), and how many files it
    takes (an older Hive's state has no ``max_members``: it takes the providers only)."""
    why = _refusal()
    real = _ours(_target())
    rec: dict[str, Any] = {}
    if real is not None:
        try:
            rec = json.loads((real / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rec = {}
    d = _VERIFIED_DIGEST.get(str(real)) if real is not None else None
    if real is not None and isinstance(d, str) and not _intact(real):
        d = None
    return {"accepts": why is None, "reason": why,
            "digest": d if isinstance(d, str) and _HEX64.fullmatch(d) else None,
            "installed_at": rec.get("installed_at") if isinstance(rec, dict) else None,
            "max_members": MAX_MEMBERS}


def _write_new(d: Path, files: dict[str, tuple[bytes, int]]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for rel in sorted(files):
        body, mode = files[rel]
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        fd = os.open(str(p), flags, mode)
        try:
            os.write(fd, body)
            os.fchmod(fd, mode)              # whatever the umask did
            os.fsync(fd)
        finally:
            os.close(fd)


def install(files: dict[str, tuple[bytes, int]], want: str) -> dict[str, Any]:
    """Install the unpacked *files* of digest *want* (module doc); the record. Raises
    ToolkitError (409 when this daemon does not take it)."""
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    why = _refusal()
    if why:
        raise ToolkitError(why, 409)
    store = _store()
    store.mkdir(parents=True, exist_ok=True)
    with open(store / ".lock", "a+", encoding="utf-8") as handle:
        try:
            flock_exclusive_nb(handle)
        except OSError:
            raise ToolkitError("another install of the toolkit is running; sync again in a moment", 423) from None
        try:
            why = _refusal()                  # judged again under the lock
            if why:
                raise ToolkitError(why, 409)
            target = _target()
            before = _ours(target)
            now = state()
            if now["digest"] == want:
                return {"digest": want, "installed_at": now["installed_at"], "files": len(files),
                        "unchanged": True}
            new = store / f"{want[:16]}-{time.time_ns()}"
            new.mkdir(mode=0o755)
            try:
                _write_new(new, files)
                at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                record = {"digest": want, "installed_at": at,
                          "files": {rel: hashlib.sha256(b).hexdigest() for rel, (b, _m) in sorted(files.items())}}
                _write_new(new, {MARKER: (json.dumps(record, indent=1).encode("utf-8"), 0o644)})
                real_new = os.path.realpath(str(new))      # known before the link names it
                _VERIFIED[real_new] = {rel: hashlib.sha256(b).hexdigest() for rel, (b, _m) in files.items()}
                _VERIFIED_DIGEST[real_new] = want
                link = target.parent / f".{target.name}.{os.getpid()}.{time.time_ns()}.tmp"
                os.symlink(str(new), str(link))
                try:
                    os.replace(str(link), str(target))
                finally:
                    if os.path.lexists(link):
                        os.unlink(link)
            except BaseException:
                _VERIFIED.pop(os.path.realpath(str(new)), None)
                _VERIFIED_DIGEST.pop(os.path.realpath(str(new)), None)
                shutil.rmtree(new, ignore_errors=True)
                raise
            for d in (_VERIFIED, _VERIFIED_DIGEST):
                for k in [k for k in d if k != os.path.realpath(str(new))]:
                    d.pop(k, None)
            for old in store.iterdir():
                if old.is_dir() and not old.is_symlink() and old != new and (before is None or old != before):
                    shutil.rmtree(old, ignore_errors=True)
            logger.info("toolkit sync: installed %s (%d files)", want[:12], len(files))
            return {"digest": want, "installed_at": at, "files": len(files)}
        finally:
            flock_unlock(handle)


# ── Host: push ───────────────────────────────────────────────────────────────
async def sync(inst: dict[str, Any]) -> dict[str, Any]:
    """Push the toolkit to the Hive *inst* when it is an SSH machine that reaches the
    private network and its copy differs (module doc). Never raises:
    ``{"status": "synced" | "up to date" | "skipped", "reason"?, "digest"?}``."""
    import asyncio
    from core.brain_sync_host import receives_internal
    if not receives_internal(inst):
        return {"status": "skipped", "reason": "not an SSH machine that reaches the private network"}
    from core.carriers import registry
    try:
        async with registry.client_for(inst, SYNC_TIMEOUT_S) as client:
            r = await client.get("/api/hive/toolkit")
            if r.status_code == 404:
                return {"status": "skipped", "reason": "this Hive's version cannot receive the toolkit"}
            have = r.json() if r.status_code == 200 else {}
            if not isinstance(have, dict):
                have = {}
            if have.get("accepts") is False:
                # one of the fixed reasons ``_refusal`` gives, else not shown
                why = have.get("reason")
                return {"status": "skipped", "reason": why if why in _REASONS else "the Hive does not take it"}
            # an older Hive says nothing of its limit: it takes its build workspace
            # providers, as it always did, and keeps them
            limit = have.get("max_members")
            whole = isinstance(limit, int) and not isinstance(limit, bool) and limit > 0
            try:
                files = await asyncio.to_thread(collect, not whole)
            except (ToolkitError, OSError) as exc:
                return {"status": "skipped", "reason": f"the toolkit could not be packed: {exc}"}
            if not files:
                return {"status": "skipped", "reason": "this machine has no toolkit"}
            if len(files) > (limit if whole else OLD_MAX_MEMBERS):
                return {"status": "skipped", "reason": "the toolkit has more files than this Hive takes"}
            want = digest(files)
            data = await asyncio.to_thread(pack, files)
            if len(data) > MAX_PACKAGE_BYTES:
                return {"status": "skipped", "reason": "the toolkit is larger than a Hive accepts"}
            if have.get("digest") == want:
                return {"status": "up to date", "digest": want}
            r = await client.put("/api/hive/toolkit", content=data,
                                 headers={"X-Toolkit-Digest": want, "Content-Type": "application/gzip"})
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    except Exception as exc:  # noqa: BLE001 — a failed push never stops the dispatch
        return {"status": "skipped", "reason": f"the Hive did not answer ({type(exc).__name__})"}
    if r.status_code != 200 or not isinstance(body, dict) or body.get("digest") != want:
        return {"status": "skipped", "reason": f"the Hive did not install it (HTTP {r.status_code})"}
    return {"status": "synced", "digest": want}


#: the Hive's reasons for not taking a toolkit, the only text of its answer shown here
_REASONS = ("only an SSH machine Hive takes the toolkit",
            "this Hive's config names another toolkit directory; it is not replaced",
            "this Hive has a toolkit SwarmAI did not install; it is not overwritten")
