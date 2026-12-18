"""An internal Brain's copies of the internal toolkit's skills and gates, kept in step with it.

``core.internal_toolkit``'s manifest lists the skills and gates an internal Brain is given;
they are COPIED into the Brain (``4-capabilities/<skill>/``, ``3-gates/<gate>.py`` and its
``test_<gate>.py``), because a Project Agent definition, a run's revision and a Hive's gates
read them from the Brain. A copy can fall behind its source, and a copy can also be a
deliberate edit made in the Brain. Telling the two apart needs what was copied, so every
copy's content hash is recorded when it is made, in one record per Brain outside every copy
(``RECORD``; the copy itself stays byte-identical to its source)::

    {"skills": {"<skill>": {"hash": "...", "at": "<UTC time>"}},
     "gates":  {"<gate>":  {"hash": "...", "at": "<UTC time>"}}}

``provision`` runs on every sync of an internal Brain (the bind path and
``SwarmWorkspaceManager.sync_internal_provisioning``, both through
``swarm_workspace_manager._provision_internal``), and for every internal Brain when the
toolkit changed since the last process start (``core.internal_toolkit_refresh``). For each skill and gate the manifest lists:

- no copy in the Brain: copy it and record its hash;
- a copy equal to the toolkit's: up to date (recorded when its record is missing or differs);
- a copy equal to its record, the toolkit's changed: replaced by the toolkit's; the old copy
  is moved first to ``STORE/replaced/<id>/`` (under the Brain's ``.artifacts/``, which never
  travels to a Hive and is never pruned) and the report names where;
- a copy that differs from its record: edited in this Brain, kept and reported;
- a copy with no record (made before this record existed): kept and reported, never guessed
  unmodified;
- a copy that is a link: never written through, reported.

A skill or gate the record names that the manifest no longer lists is left as it is and
reported. Nothing is deleted. Without a toolkit nothing here runs.

The hash (``tree_hash``, ``gate_hash``): sha256 over the sorted relative paths, each with the
sha256 of its bytes (a link: of its target), leaving out ``__pycache__/``, ``*.pyc``,
``.DS_Store`` and ``*.lock`` sidecars, the files Brain sync leaves out too.

Public: ``RECORD``, ``STORE``, ``tree_hash(root)``, ``gate_hash(directory, name)``,
``provision(project_dir, skills_root)``, ``failures(lines)``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

#: the Brain's record of what was copied, relative to the Brain
RECORD = ".artifacts/internal-provisioning.json"
#: where replaced copies are kept and refreshes are staged, relative to the Brain
STORE = ".artifacts/internal-provisioning"

#: what a copy leaves out (build and cache junk) and what the hash leaves out
_COPY_IGNORE = ("__pycache__", "*.pyc", ".DS_Store")
_SKIP_DIRS = frozenset({"__pycache__"})
_SKIP_NAMES = frozenset({".DS_Store"})
_SKIP_SUFFIXES = (".pyc", ".lock")


# ── hashing ──────────────────────────────────────────────────────────────────

def _digest(entries: Iterable[tuple[str, bytes, bytes]]) -> str:
    """sha256 over (relative path, kind, sha256 of data), sorted by path."""
    h = hashlib.sha256()
    for rel, kind, data in sorted(entries):
        h.update(rel.encode("utf-8") + b"\0" + kind + b"\0"
                 + hashlib.sha256(data).hexdigest().encode("ascii") + b"\n")
    return h.hexdigest()


def _entry(path: Path, rel: str) -> Optional[tuple[str, bytes, bytes]]:
    if path.is_symlink():
        return (rel, b"link", os.readlink(path).encode("utf-8", "surrogateescape"))
    if path.is_file():
        return (rel, b"file", path.read_bytes())
    return None              # a fifo, a socket: no content to compare


def tree_hash(root: Path) -> str:
    """The content hash of the directory *root* (links are hashed as links, never
    followed). Raises ``OSError`` for a file that cannot be read."""
    root = Path(root)
    entries: list[tuple[str, bytes, bytes]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        keep = []
        for d in dirnames:
            if d in _SKIP_DIRS:
                continue
            if (base / d).is_symlink():
                filenames.append(d)          # a linked directory is a link entry
            else:
                keep.append(d)
        dirnames[:] = keep
        for name in filenames:
            if name in _SKIP_NAMES or name.endswith(_SKIP_SUFFIXES):
                continue
            p = base / name
            e = _entry(p, p.relative_to(root).as_posix())
            if e is not None:
                entries.append(e)
    return _digest(entries)


def _gate_files(name: str) -> tuple[str, str]:
    return f"{name}.py", f"test_{name}.py"


def gate_hash(directory: Path, name: str) -> str:
    """The content hash of gate *name* in *directory*: ``<name>.py`` and, when there,
    ``test_<name>.py`` (a link is hashed as a link)."""
    entries = []
    for f in _gate_files(name):
        p = Path(directory) / f
        if os.path.lexists(p):
            e = _entry(p, f)
            if e is not None:
                entries.append(e)
    return _digest(entries)


def _source_gate_hash(src: Path, name: str) -> str:
    """The hash of what ``gate_templates.install`` copies from *src*: the gate and its
    test, each only when it is a regular file that is not a link."""
    entries = []
    for f, p in zip(_gate_files(name), (src, src.with_name(f"test_{name}.py"))):
        if p.is_file() and not p.is_symlink():
            entries.append((f, b"file", p.read_bytes()))
    return _digest(entries)


# ── the record ───────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_record(project_dir: Path) -> dict:
    """The Brain's record, ``{"skills": {...}, "gates": {...}}``. One that cannot be read
    is renamed aside (``.corrupt-<time>``) and an empty record returned: with no record
    nothing is taken for unmodified, so nothing is overwritten."""
    p = project_dir / RECORD
    empty: dict = {"skills": {}, "gates": {}}
    if not p.exists():
        return empty
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        aside = p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%dT%H%M%S')}")
        logger.warning("internal_provisioning: %s cannot be read (%s); set aside as %s",
                       p, exc, aside.name)
        try:
            os.replace(p, aside)
        except OSError:
            pass
        return empty
    for key in ("skills", "gates"):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def _write_record(project_dir: Path, record: dict) -> None:
    """Write the record through a temp file in its own directory and ``os.replace``: a
    reader sees the old record or the new one, never a part."""
    p = project_dir / RECORD
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()


def _recorded(record: dict, kind: str, name: str) -> Optional[str]:
    row = record[kind].get(name)
    h = row.get("hash") if isinstance(row, dict) else None
    return h if isinstance(h, str) else None


# ── replacing a copy, preserve first ─────────────────────────────────────────

def _new_id() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(3)


def _copy_skill(project_dir: Path, src: Path, dst: Path) -> str:
    """Copy the skill *src* to the absent *dst* through a staging directory, so a copy
    that stops part way never leaves a partial skill in the Brain. Returns its hash."""
    staging = project_dir / STORE / "staging" / _new_id()
    staged = staging / dst.name
    try:
        shutil.copytree(src, staged, symlinks=True, ignore=shutil.ignore_patterns(*_COPY_IGNORE))
        h = tree_hash(staged)
        if os.path.lexists(dst):
            raise FileExistsError(f"{dst} appeared while it was being copied")
        shutil.move(str(staged), str(dst))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return h


def _refresh_skill(project_dir: Path, src: Path, dst: Path, rel: str) -> tuple[str, str]:
    """Replace the skill copy *dst* by *src*: copy *src* into a staging directory, move
    the old copy to ``STORE/replaced/<id>/<rel>``, then move the staged copy in (the old
    one is moved back when that fails). Returns (hash of the new copy, where the old one
    is, relative to the Brain)."""
    rid = _new_id()
    store = project_dir / STORE
    staging = store / "staging" / rid
    staged = staging / dst.name
    try:
        shutil.copytree(src, staged, symlinks=True, ignore=shutil.ignore_patterns(*_COPY_IGNORE))
        new_hash = tree_hash(staged)
        kept = store / "replaced" / rid / rel
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst), str(kept))
        if os.path.lexists(dst):
            # moved by copy-then-delete and the delete stopped part way: the whole old copy
            # is in kept/; a move now would land inside what is left
            raise OSError(f"the old copy of {rel} was not moved out whole; it is at {kept}")
        try:
            shutil.move(str(staged), str(dst))
        except BaseException:
            if not os.path.lexists(dst):
                shutil.move(str(kept), str(dst))
            raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return new_hash, kept.relative_to(project_dir).as_posix()


def _refresh_gate(project_dir: Path, gates_root: Path, src: Path, name: str) -> tuple[str, str]:
    """Replace gate *name*'s files in *gates_root* by *src*'s (the gate and its test), all
    or nothing: the new files are staged and every existing one is copied to
    ``STORE/replaced/<id>/3-gates/`` before any is touched; then each is put in place
    (``os.replace``; a file the source no longer has is removed, its copy kept). When a
    step fails, the files already changed are put back from the kept copies, so the gate
    is still the one its record names. Returns (hash of the new gate, where the old one
    is)."""
    rid = _new_id()
    store = project_dir / STORE
    kept = store / "replaced" / rid / "3-gates"
    staging = store / "staging" / rid
    sources = dict(zip(_gate_files(name), (src, src.with_name(f"test_{name}.py"))))
    changed: list[str] = []
    try:
        kept.mkdir(parents=True, exist_ok=True)
        staging.mkdir(parents=True, exist_ok=True)
        new: dict[str, Path] = {}
        for f, s in sources.items():
            if s.is_file() and not s.is_symlink():
                new[f] = staging / f
                new[f].write_bytes(s.read_bytes())
            if (gates_root / f).is_file():
                shutil.copy2(gates_root / f, kept / f)
        try:
            for f in sources:
                dst = gates_root / f
                if f in new:
                    changed.append(f)
                    os.replace(new[f], dst)
                elif dst.is_file():
                    changed.append(f)
                    os.unlink(dst)           # its copy is in kept/
        except BaseException:
            for f in changed:                # put the old gate back as it was
                dst = gates_root / f
                if (kept / f).is_file():
                    shutil.copy2(kept / f, dst)
                elif dst.is_file():
                    os.unlink(dst)
            raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return gate_hash(gates_root, name), (kept / f"{name}.py").relative_to(project_dir).as_posix()


# ── one sync ─────────────────────────────────────────────────────────────────

def _decide(copy_hash: str, source_hash: str, recorded: Optional[str]) -> str:
    """What one existing copy needs: ``current`` | ``refresh`` | ``edited`` | ``unknown``."""
    if copy_hash == source_hash:
        return "current"
    if recorded is None:
        return "unknown"
    return "refresh" if copy_hash == recorded else "edited"


_KEPT = {"edited": "kept: edited in this Brain", "unknown": "kept: no provenance"}
_NOT_CHECKED = "not checked: "
_NOT_RECORDED = "provenance not recorded: "


def failures(lines: Iterable[str]) -> list[str]:
    """The lines of a ``provision`` report that say something could not be done: a copy
    that could not be checked or refreshed, or a record that was not written."""
    return [ln for ln in lines if f"(internal, {_NOT_CHECKED}" in ln
            or f"(internal, {_NOT_RECORDED}" in ln]


def provision(project_dir: Path, skills_root: Path) -> list[str]:
    """Bring an internal Brain's copies of the manifest's skills and gates in step with the
    toolkit (the rules in this module's doc) and return what it did, one line per skill or
    gate: ``<path> (internal)`` copied, ``(internal, refreshed; the old copy is at <path>)``,
    ``(internal, kept: edited in this Brain)``, ``(internal, kept: no provenance)``,
    ``(internal, kept: a link, not a copy)``, ``(internal, no longer in the toolkit; left
    as it is)``, ``(internal, not checked: <why>)``, ``(internal, provenance not recorded:
    <why>)``. An up-to-date copy is not listed. Raises ``internal_toolkit.ToolkitError``
    for a manifest that cannot be used. No toolkit: nothing, and nothing is written."""
    from core import internal_toolkit as tk
    m = tk.manifest()
    if m is None:
        return []
    from core.run_lock import run_lock
    project_dir = Path(project_dir).absolute()
    with run_lock(project_dir / STORE):      # one sync of a Brain at a time
        return _provision(project_dir, Path(skills_root), m)


def _provision(project_dir: Path, skills_root: Path, m) -> list[str]:
    from core import internal_toolkit as tk
    from core.ddd_paths import ddd_write_path
    from core.gate_templates import install as install_gate
    record = _read_record(project_dir)
    before = json.dumps(record, sort_keys=True)
    out: list[str] = []

    def note(kind: str, name: str, h: str) -> None:
        if _recorded(record, kind, name) != h:
            record[kind][name] = {"hash": h, "at": _now()}

    src_root = tk.skills_dir()
    for name in m.skills:
        src, dst = src_root / name, skills_root / name
        rel = f"4-capabilities/{name}"
        if not src.is_dir() or src.is_symlink():
            continue                         # the toolkit lacks it (internal_toolchain_missing says so)
        try:
            if not os.path.lexists(dst):
                note("skills", name, _copy_skill(project_dir, src, dst))
                out.append(f"{rel}/ (internal)")
                continue
            if dst.is_symlink() or not dst.is_dir():
                out.append(f"{rel}/ (internal, kept: a link, not a copy)")
                continue
            source_hash = tree_hash(src)
            action = _decide(tree_hash(dst), source_hash, _recorded(record, "skills", name))
            if action == "current":
                note("skills", name, source_hash)
            elif action == "refresh":
                new_hash, kept = _refresh_skill(project_dir, src, dst, rel)
                note("skills", name, new_hash)
                out.append(f"{rel}/ (internal, refreshed; the old copy is at {kept})")
            else:
                out.append(f"{rel}/ (internal, {_KEPT[action]})")
        except OSError as exc:
            logger.warning("internal_provisioning: %s of %s: %s", rel, project_dir.name, exc)
            out.append(f"{rel}/ (internal, {_NOT_CHECKED}{exc.strerror or exc})")

    gates_root = ddd_write_path(project_dir, "gates")
    gates_ok = not gates_root.is_symlink() and gates_root.resolve().is_relative_to(project_dir.resolve())
    for gate in m.gates:
        src = tk.gate_source(gate)
        if src is None:
            continue
        rel = f"3-gates/{gate}.py"
        try:
            main = gates_root / f"{gate}.py"
            if not os.path.lexists(main) or not gates_ok:
                copied = install_gate(project_dir, gate, source=src)   # refuses a bad gates_root
                out += [f"{f} (internal)" for f in copied]
                if gate_hash(gates_root, gate) == _source_gate_hash(src, gate):
                    note("gates", gate, gate_hash(gates_root, gate))
                continue
            if any((gates_root / f).is_symlink() for f in _gate_files(gate)):
                out.append(f"{rel} (internal, kept: a link, not a copy)")
                continue
            source_hash = _source_gate_hash(src, gate)
            action = _decide(gate_hash(gates_root, gate), source_hash,
                             _recorded(record, "gates", gate))
            if action == "current":
                note("gates", gate, source_hash)
            elif action == "refresh":
                new_hash, kept = _refresh_gate(project_dir, gates_root, src, gate)
                note("gates", gate, new_hash)
                out.append(f"{rel} (internal, refreshed; the old copy is at {kept})")
            else:
                out.append(f"{rel} (internal, {_KEPT[action]})")
        except OSError as exc:
            logger.warning("internal_provisioning: %s of %s: %s", rel, project_dir.name, exc)
            out.append(f"{rel} (internal, {_NOT_CHECKED}{exc.strerror or exc})")

    # what the record names that the manifest no longer lists: left as it is, said
    for name in sorted(set(record["skills"]) - set(m.skills)):
        if (skills_root / name).is_dir():
            out.append(f"4-capabilities/{name}/ (internal, no longer in the toolkit; left as it is)")
    for gate in sorted(set(record["gates"]) - set(m.gates)):
        if os.path.lexists(gates_root / f"{gate}.py"):
            out.append(f"3-gates/{gate}.py (internal, no longer in the toolkit; left as it is)")

    if json.dumps(record, sort_keys=True) != before:
        try:
            _write_record(project_dir, record)
        except OSError as exc:
            # the copies stand; a copy equal to the toolkit is recorded by the next sync
            logger.warning("internal_provisioning: the record of %s was not written: %s",
                           project_dir.name, exc)
            out.append(f"{RECORD} (internal, {_NOT_RECORDED}{exc.strerror or exc})")
    return out
