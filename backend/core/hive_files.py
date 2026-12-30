"""The files a Hive run writes, brought back into the run's Brain (design
docs/design/2026-10-30-hive-run-files-back.md).

**On the Hive** (``stage_files`` then ``seal_files``, from ``hive_records.seal_turn``):
each file the turn's ``turn_deliverables`` block lists is sealed as a ``file`` entry of
the run record whose manifest line carries ``path``, the file's path relative to the
workspace. That block names only what the session saw written (the Write and Edit tools,
and the Bash commands whose target its parser reads), so a file a script, a ``cp`` into a
directory or a path built at runtime wrote is not in it. The directory the release
removes is the one whose files must come back, so ``outputs_changed`` adds the regular
files of ``Outputs/<work_id>/`` of the order the session runs (core/hive_workspace
``order_of_session``, ``outputs_files``: never through a link) that the turn does not list,
that lie under no ``NOT_RETURNED_DIRS`` folder and that changed since a turn last sealed
them or said why not (their mtime, ctime and size, taken before the copy, against
``SEALED_OUTPUTS`` in the session's record, which ``note_outputs`` writes). Each one is
staged and sealed like a listed file while the session's whole record stays within
``OUTPUTS_SHARE`` of what the host keeps of a run; the rest are named ``over_budget``, so
the outputs leave the other half to later turns. ``outputs_block`` lists them on the
turn's last row in the turn entry (those not sealed first, at most ``MAX_OUTPUT_FILES``,
``omitted`` counting the rest), so the host lists, places and waits for them like any
other, and a file named not sealed holds the release with its reason until it changes.

Each file is read once, before the turn's entry, through directory descriptors
opened without following a link and only as a regular file, into a temporary file of the
record; it is sealed from there after the turn's entry. Not sealed: a path outside the
workspace, under ``Hive/`` (repositories come back as bundles, the record and inbox live
there), a secret path, a link, a file larger than what the host keeps of a run
(``hive_records.MAX_KEPT_BYTES``: ``too_large``, never cut), a file that is gone.
Each listed file not sealed is named with its reason (one of
``NOT_SEALED``) and, when known, its ``path`` in the turn entry's ``not_sealed`` list,
which a host before it ignores. A file read but then not sealed (sealing it failed after
the turn's entry) has no reason: it holds the run like any file not heard of.

**On the host** (``place``, from ``hive_records.pull`` once an entry is kept and its
sha256 checked): the entry's ``path`` passed ``safe_rel`` at validation; the bytes are
written to ``<Brain dir>/deliverables/hive/<YYYY-MM-DD>-<dispatch>/<path>``, the Brain
being the dispatch row's ``project_agent.brain`` (the General Brain when none),
through no-follow directory descriptors to a fresh name renamed into place
(core/brain_sync); the kept copy in the record is then removed. A file that could not be
placed is tried again at the next pull and its reason kept (``placed``). Returned files
are deliverables, not knowledge: the Library index skips ``deliverables/hive/``
(core/knowledge_store), so nothing a Hive wrote reaches recall except through CDF. After
each pull ``note_not_sealed`` keeps the reasons the new turn entries give
(``not-sealed.json``, the newest per listed path, with its turn's seq); ``not_sealed``
reads them: a ``gone`` one only for a file that never came back in any entry (once it
came, its placement decides), any other one unless the file came back after it.

- ``safe_rel(rel)``                         — a plain relative path a file may come back as
- ``outputs_changed(workspace, session, rows)`` — Hive: the order's changed outputs the rows
  do not list (to seal, and over the share), and the marks of every outputs file
- ``outputs_block(paths, not_sealed)``    — Hive: those as a ``turn_deliverables`` block
- ``note_outputs(workspace, session, marks, sealed, not_sealed)`` — Hive: mark what a turn
  settled
- ``deliverable_paths(rows)``               — absolute paths the rows' blocks list
- ``stage_files(workspace, session, rows, extra)`` — Hive: read them, or say why not; never raises
- ``seal_files(workspace, session, staged)`` — Hive: seal what was read; never raises
- ``destination(workspace, row)``           — host: (Brain dir, the run's folder under it)
- ``place_pending(row, record_dir)``        — host: place every kept entry not placed yet
- ``list_outputs(row)``                     — host: list the placed ones as outputs of
  the session that answers for the run (which Canvas tab shows one: ``acceptance_pictures``)
- ``placed(dispatch_id)``                   — host: where each one went, or why not
- ``returned(dispatch_id)``                 — host: the placed ones with their record's sha256
- ``run_file(path)`` / ``acceptance_pictures(paths)`` — host: the run a placed file is of; which
  files are pictures a run took while it checked a change it brought commits of
- ``evidence_runs(runs)``                   — host: the runs whose pictures those are, by their records
- ``note_not_sealed(record_dir)`` / ``not_sealed(dispatch_id)`` — host: why a listed file
  never came
"""
from __future__ import annotations

import errno
import json
import logging
import os
import re
import secrets
import stat
from pathlib import Path
from typing import Any, Iterable, NamedTuple, Optional

logger = logging.getLogger(__name__)

#: where returned files go, under the Brain's directory
DELIVERABLES = ("deliverables", "hive")
PLACED = "placed.json"
NOT_SEALED_FILE = "not-sealed.json"
_MAX_REL = 400

#: why a listed file was not sealed (the turn entry's ``not_sealed``). Two let the host stop
#: waiting for it (core/swarm_out_settle._files_here): ``gone`` (the file, or a directory on
#: its way, does not exist: nothing of it is left for the release to remove) and ``hive``
#: (it lies under ``Hive/``, which never comes back, so no wait can bring it). Every other
#: reason may leave bytes that only the Hive has and that a later turn could still return.
NOT_SEALED = ("gone", "link", "not_regular", "unreadable", "too_large", "outside", "hive",
              "secret", "not_returnable", "error", "over_budget")
#: reasons one turn entry gives (a turn_deliverables block lists at most 200 files)
MAX_NOT_SEALED = 200
#: the reasons that hold nothing back (core/swarm_out_settle): nothing of the file is left
#: for the release to remove, or no wait can bring it
HOLDS_NOTHING = frozenset({"gone", "hive"})

#: files of the order's outputs directory one turn entry lists (``outputs_block``); every
#: changed one is sealed, listed or not
MAX_OUTPUT_FILES = MAX_NOT_SEALED
#: the part of what the host keeps of a run (``hive_records.MAX_KEPT_ENTRIES`` entries,
#: ``MAX_KEPT_BYTES`` bytes) a session's record may reach before the outputs directory adds
#: no more to it (``over_budget``): the other half stays for later turn entries, the files
#: later turns list and their bundles, so a large outputs tree or a file rewritten every
#: turn does not use up the room those need (they may still use it up themselves)
OUTPUTS_SHARE = 0.5
#: reasons a file of the outputs directory is tried again by the next turn though unchanged
RETRIED = ("unreadable", "error")
#: in a session's record: ``{path relative to the workspace: [mtime_ns, ctime_ns, size]}``
#: of each outputs file as it was when a turn last sealed it or said why not
SEALED_OUTPUTS = "sealed-outputs.json"
#: folders under ``Outputs/<work_id>/`` whose files never come back: version-control
#: internals (a clone's ``.git/config`` can hold a token) and tool caches or installed
#: packages, rebuilt from their sources (also any ``*.egg-info``)
NOT_RETURNED_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".tox",
                               ".nox", ".eggs", ".mypy_cache", ".pytest_cache", ".ruff_cache",
                               ".cache", ".gradle", "site-packages"})


def keep_reasons(items: list[dict], scope: Optional[str] = None) -> list[dict]:
    """The ``not_sealed`` items one turn entry carries, at most ``MAX_NOT_SEALED``, in this
    order (each group in its own order): the reasons that hold the release for a file under
    *scope* (``Outputs/<work_id>/``, the directory the release removes: only there does a
    reason hold, core/swarm_out_settle), the other reasons that would hold, then those that
    hold nothing. So a cut never drops a reason that keeps the only copy of a file from
    being removed for one that cannot. Past ``MAX_NOT_SEALED`` such reasons the rest are
    left out of this entry: the release is held by those kept, and an outputs file left out
    is not marked (``note_outputs``), so a later turn, if there is one, names it again."""
    def rank(x: dict) -> int:
        if x.get("why") in HOLDS_NOTHING:
            return 2
        names = [n for n in (x.get("path"), x.get("listed")) if isinstance(n, str)]
        inside = bool(scope) and any(("/" + n.lstrip("/")).find("/" + scope.strip("/") + "/") >= 0
                                     for n in names)       # as core/swarm_out_settle matches it
        return 0 if inside else 1
    return sorted(items, key=rank)[:MAX_NOT_SEALED]


def is_returned(parts: Any) -> bool:
    """True for a path (its parts) under a ``deliverables/hive/`` folder: a file a Hive run
    brought back. Readers of knowledge skip it (Library index, CDF's corpus): it is a
    deliverable on disk, and what a Hive wrote reaches cognition only through CDF."""
    parts = tuple(parts)
    return any(parts[k:k + 2] == DELIVERABLES for k in range(len(parts) - 1))


#: a returned file's place (``destination``): its run and the path it came back as
_RUN_FILE = re.compile(r"(?:^|/)deliverables/hive/(?:\d{4}-\d{2}-\d{2}|undated)-(so_[0-9a-f]{12})/(.+)$")


class RunFile(NamedTuple):
    """A file a run brought back: the run, the path it came back as and, from
    ``acceptance_pictures``, the task's title and whether the picture was cleared
    (core/hive_evidence)."""
    run: str
    path: str
    title: str = ""
    cleared: bool = False


def run_file(path: str) -> Optional[RunFile]:
    """The run a file under ``deliverables/hive/<day>-<dispatch>/`` came back from, by its
    path alone; None for any other file."""
    m = _RUN_FILE.search(path.replace("\\", "/"))
    return RunFile(m.group(1), m.group(2)) if m else None


def evidence_runs(runs: Iterable[str]) -> dict[str, dict]:
    """Those of *runs* whose pictures are acceptance evidence, by their records, with their line
    of the dispatch log. A run whose record, or whose line in the log, is gone is none. Raises
    (OSError, ValueError) when the log cannot be read. Blocking (a manifest per run, the
    dispatch log once)."""
    from core import hive_records, hive_return, swarm_out
    runs = {r for r in runs if hive_records.brought_commits(r)}
    return {r["dispatch_id"]: r for r in (swarm_out._read_log() if runs else ())
            if r["dispatch_id"] in runs and hive_return.returns_commits(r)}


def acceptance_pictures(paths: Iterable[str]) -> dict[str, RunFile]:
    """Those of *paths* that are acceptance evidence and no product: a picture a run brought
    back that also brought back commits, so it was taken while that change was checked. The
    one rule for it; ``ProductRegistry`` asks it for every list of products, each time the
    list is read (a row recorded earlier follows it too). Not evidence: any other kind of
    file; a picture of a run without commits, or of one sent for an answer or a document
    (``hive_return.returns_commits``: what it committed was delivered from where it worked,
    the picture is what was asked for); one that neither the note beside the files
    (core/hive_evidence: it outlives the run's record) nor the record (``evidence_runs``)
    speaks for. Blocking (a note per run, or its manifest and the dispatch log once); never
    raises."""
    from core import hive_evidence, swarm_out_settle
    from core.product_registry import IMAGE_EXTENSIONS
    found = {p: f for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXTENSIONS and (f := run_file(p))}
    if not found:
        return {}
    from core.project_registry import get_swarmws
    folder = {p: Path(get_swarmws(), p[:-len(f.path)]) for p, f in found.items()}
    said: dict = {d: hive_evidence.read_note(d) for d in set(folder.values())}
    try:
        rows = evidence_runs({f.run for p, f in found.items() if not said[folder[p]]})
    except (OSError, ValueError) as exc:
        logger.warning("hive_files: the dispatch log was not read (%s)", type(exc).__name__)
        rows = {}
    cleared = {run: swarm_out_settle.cleared_screenshots(run) for run in {f.run for f in found.values()}}
    return {p: f._replace(title=str(by.get("title") or ""), cleared=f.path in cleared[f.run])
            for p, f in found.items() if (by := said[folder[p]] or rows.get(f.run))}


def safe_rel(rel: Any) -> bool:
    """A ``/``-separated relative path with plain segments, not secret, not under ``Hive/``."""
    from core.brain_bootstrap.repo_read import is_secret_path
    if not isinstance(rel, str) or not rel or len(rel) > _MAX_REL or rel.startswith("/") \
            or "\\" in rel or "\0" in rel:
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts) or parts[0] == "Hive":
        return False
    return not is_secret_path(rel)


def deliverable_paths(rows: list[dict]) -> list[str]:
    """The ``absolutePath`` of each file the rows' ``turn_deliverables`` blocks list, in
    order, each once (a later listing of the same file is the same file)."""
    out: list[str] = []
    for r in rows or []:
        content = r.get("content") if isinstance(r, dict) else None
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict) or b.get("type") != "turn_deliverables":
                continue
            for f in b.get("files") if isinstance(b.get("files"), list) else []:
                ap = f.get("absolutePath") if isinstance(f, dict) else None
                if isinstance(ap, str) and ap and ap not in out:
                    out.append(ap)
    return out


class _Skip(Exception):
    """A listed file that is not sealed; ``why`` is one of NOT_SEALED, ``rel`` its path
    relative to the workspace once known."""

    def __init__(self, why: str, rel: Optional[str] = None) -> None:
        super().__init__(why)
        self.why = why
        self.rel = rel


def _path_class(rel: str) -> Optional[str]:
    """None for a path that comes back (``safe_rel``), else why it does not."""
    from core.brain_bootstrap.repo_read import is_secret_path
    if safe_rel(rel):
        return None
    parts = rel.split("/")
    if not any(p in ("", ".", "..") for p in parts) and parts[0] == "Hive":
        return "hive"
    return "secret" if rel and is_secret_path(rel) else "not_returnable"


def _copy(workspace: Path, abs_path: str, cap: int, out: Any) -> str:
    """Copy one deliverable into the binary file ``out``; its path relative to the
    workspace, or _Skip with the reason. A missing file or directory on the way
    (ENOENT) is ``gone``; a link there (ELOOP, or ENOTDIR for a file where a directory
    belongs) is ``link``, never ``gone``."""
    from core import brain_sync
    p = os.path.normpath(abs_path)
    # the watcher may report the workspace by its link-resolved name or as configured
    ws = next((w for w in (os.path.abspath(str(workspace)), os.path.realpath(str(workspace)))
               if p.startswith(w + os.sep)), None)
    if ws is None:
        raise _Skip("outside")
    rel = p[len(ws) + 1:].replace(os.sep, "/")
    why = _path_class(rel)
    if why:
        raise _Skip(why)
    root = os.open(os.path.realpath(str(workspace)), brain_sync._DIR_FLAGS)   # rel is the same under either form
    try:
        try:
            dfd, name = brain_sync._walk_to(root, rel, create=False)
        except FileNotFoundError:
            raise _Skip("gone", rel) from None
        except brain_sync.SyncError:
            raise _Skip("link", rel) from None
    finally:
        os.close(root)
    try:
        try:
            fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
                         dir_fd=dfd)
        except FileNotFoundError:
            raise _Skip("gone", rel) from None
        except OSError as exc:
            raise _Skip("link" if exc.errno in (errno.ELOOP, getattr(errno, "EMLINK", -1)) else "unreadable",
                        rel) from None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise _Skip("not_regular", rel)
            if st.st_size > cap:
                raise _Skip("too_large", rel)
            size = 0
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    break
                size += len(b)
                if size > cap:
                    raise _Skip("too_large", rel)
                out.write(b)
            return rel
        finally:
            os.close(fd)
    finally:
        os.close(dfd)


_RUN_ID_RE = re.compile(r"run_[0-9a-f]{8,32}")


def report_paths(workspace: Path, rows: list[dict]) -> list[str]:
    """The ``REPORT.md`` of each pipeline run that ended in these rows (a
    ``pipeline_summary`` block names it; the run engine writes it, so no
    ``turn_deliverables`` lists it), at ``Projects/<P>/.artifacts/runs/<id>/`` (design
    dispatch-center §3: the run's report comes back with the run)."""
    ids: list[str] = []
    for r in rows or []:
        content = r.get("content") if isinstance(r, dict) else None
        for b in content if isinstance(content, list) else []:
            rid = b.get("runId") if isinstance(b, dict) and b.get("type") == "pipeline_summary" else None
            if isinstance(rid, str) and _RUN_ID_RE.fullmatch(rid) and rid not in ids:
                ids.append(rid)
    out: list[str] = []
    for rid in ids:
        for p in sorted(Path(workspace).glob(f"Projects/*/.artifacts/runs/{rid}/REPORT.md"))[:1]:
            out.append(str(p))
    return out


def stage_files(workspace: Path, session_id: str, rows: list[dict],
                extra: list[str] = ()) -> tuple[list[tuple[str, str, Path]], list[dict]]:
    """Read each deliverable the rows list, the report of each pipeline run that ended in
    them (``report_paths``) and each of *extra* (the order's changed outputs,
    ``outputs_changed``), into a temporary file of the session's record, once,
    before the turn's entry is sealed: ``(staged, not_sealed)``. ``staged``:
    ``[(listed path, path relative to the workspace, temporary file)]`` for ``seal_files``;
    ``not_sealed``: ``[{"listed", "why"[, "path"]}]`` for each listed or *extra* file that
    is not read, ``why`` one of NOT_SEALED, ``path`` relative to the workspace when it is
    one (a report no turn lists is only logged), every one: the turn entry's cut is
    ``keep_reasons``, which keeps the reasons that hold first.
    Never raises: what could not be staged is not sealed."""
    from core import hive_records
    staged: list[tuple[str, str, Path]] = []
    not_sealed: list[dict] = []
    try:
        listed = deliverable_paths(rows)
        try:
            reports = report_paths(workspace, rows)
        except OSError:
            reports = []
        named = set(listed) | set(extra)
        for ap in [*listed, *[r for r in reports if r not in listed],
                   *[x for x in extra if x not in listed]]:
            tmp: Optional[Path] = None
            why: Optional[str] = None
            rel: Optional[str] = None
            try:
                if len(ap) > hive_records.LISTED_MAX:
                    raise _Skip("not_returnable")
                tmp = hive_records.tmp_path(workspace, session_id, "file")
                with open(tmp, "xb") as out:
                    rel = _copy(Path(workspace), ap, hive_records.MAX_BYTES["file"], out)
                staged.append((ap, rel, tmp))
                continue
            except _Skip as skip:
                why, rel = skip.why, skip.rel
                logger.info("hive_files: %s not sealed for %s (%s)", os.path.basename(ap), session_id, why)
            except Exception as exc:  # noqa: BLE001 — the record never breaks the turn
                why = "error"
                logger.warning("hive_files: %s not sealed for %s (%s)", os.path.basename(ap), session_id,
                               type(exc).__name__)
            if tmp is not None:
                tmp.unlink(missing_ok=True)
            if ap in named and len(ap) <= hive_records.LISTED_MAX:
                not_sealed.append({"listed": ap, "why": why, **({"path": rel} if rel else {})})
    except Exception as exc:  # noqa: BLE001 — the record never breaks the turn
        logger.warning("hive_files: files of %s not staged (%s)", session_id, type(exc).__name__)
    return staged, not_sealed


def _ws_rel(workspace: Path, abs_path: str) -> Optional[str]:
    """*abs_path* relative to the workspace, by its configured or its link-resolved name
    (as ``_copy`` reads it), or None outside it."""
    p = os.path.normpath(abs_path)
    for w in (os.path.abspath(str(workspace)), os.path.realpath(str(workspace))):
        if p.startswith(w + os.sep):
            return p[len(w) + 1:].replace(os.sep, "/")
    return None


def _sealed_marks(workspace: Path, session_id: str) -> dict:
    from core import hive_records
    try:
        v = json.loads((hive_records.session_dir(workspace, session_id) / SEALED_OUTPUTS)
                       .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _record_use(workspace: Path, session_id: str) -> tuple[int, int]:
    """(entries, bytes) of the session's record as the host counts them against what it
    keeps of a run (core/hive_records ``pull``), from the Hive's side: every entry, and the
    bytes of every entry but a bundle, and of the newest bundle of each repository (the
    host drops older ones). A file the host has placed no longer takes bytes there; the
    Hive cannot see that, so this errs on the side of more."""
    from core import hive_records
    try:
        es = hive_records._read_manifest(hive_records.session_dir(workspace, session_id))
    except (OSError, ValueError):
        return 0, 0
    newest: dict = {}
    for e in es:
        if e.get("kind") == "bundle":
            newest[e.get("key")] = e
    sized = [e for e in es if e.get("kind") != "bundle"] + list(newest.values())
    return len(es), sum(e["size"] for e in sized if isinstance(e.get("size"), int))


def outputs_changed(workspace: Path, session_id: str, rows: list[dict],
                    pending: tuple[int, int] = (0, 0)) -> tuple[list[str], list[dict], dict[str, list[int]]]:
    """``(paths, over, marks)``: the regular files in ``Outputs/<work_id>/`` of the order
    *session_id* runs that *rows* do not list, that lie under no ``NOT_RETURNED_DIRS``
    folder and that changed since their last turn (none when the session runs no order),
    in order: ``paths`` to seal while the session's record (``_record_use``, plus
    *pending*: the entries and bytes this turn already stages, its own entry included)
    stays within ``OUTPUTS_SHARE`` of what the host keeps of a run, ``over`` the rest as
    ``not_sealed`` items (``over_budget``); and ``marks``, ``{rel: [mtime_ns, ctime_ns,
    size]}`` of every file there now, taken before any of them is read. Never raises: a
    failure adds nothing."""
    from core import hive_records, hive_workspace
    try:
        wid = hive_workspace.order_of_session(workspace, session_id)
        if wid is None:
            return [], [], {}
        listed = {r for r in (_ws_rel(workspace, ap) for ap in deliverable_paths(rows)) if r}
        done = _sealed_marks(workspace, session_id)
        n, used = _record_use(workspace, session_id)
        n_left = int(hive_records.MAX_KEPT_ENTRIES * OUTPUTS_SHARE) - n - pending[0]
        bytes_left = int(hive_records.MAX_KEPT_BYTES * OUTPUTS_SHARE) - used - pending[1]
        top = len(hive_workspace.outputs_rel(wid).split("/"))
        paths: list[str] = []
        over: list[dict] = []
        marks: dict[str, list[int]] = {}
        for p in hive_workspace.outputs_files(workspace, wid):
            rel = _ws_rel(workspace, str(p))
            if rel is None or any(_not_returned(part) for part in rel.split("/")[top:-1]):
                continue
            try:
                st = p.lstat()
            except OSError:
                continue
            marks[rel] = [st.st_mtime_ns, st.st_ctime_ns, st.st_size]
            if rel in listed or done.get(rel) == marks[rel]:
                continue
            if n_left <= 0 or st.st_size > bytes_left:
                over.append({"listed": str(p), "why": "over_budget", "path": rel})
                continue
            paths.append(str(p))
            n_left -= 1
            bytes_left -= st.st_size
        if paths or over:
            logger.info("hive_files: %d changed files of %s added to the turn of %s (%d over its share)",
                        len(paths), hive_workspace.outputs_rel(wid), session_id, len(over))
        return paths, over, marks
    except Exception as exc:  # noqa: BLE001 — the record never breaks the turn
        logger.warning("hive_files: outputs of %s not listed (%s)", session_id, type(exc).__name__)
        return [], [], {}


def _not_returned(part: str) -> bool:
    return part in NOT_RETURNED_DIRS or part.endswith(".egg-info")


def outputs_block(paths: list[str], not_sealed: list[dict]) -> Optional[dict]:
    """The ``turn_deliverables`` block of *paths* (``outputs_changed``: those sealed and
    those over the share) for the turn entry, None when there are none: the ones
    *not_sealed* names first (their reason holds the release only for a listed path), then
    the others, at most ``MAX_OUTPUT_FILES``; ``omitted`` counts every one not listed. A
    sealed file left out of the list still comes back."""
    if not paths:
        return None
    failed = {n.get("listed") for n in not_sealed or [] if isinstance(n, dict)}
    order = [p for p in paths if p in failed] + [p for p in paths if p not in failed]
    shown = order[:MAX_OUTPUT_FILES]
    left = len(order) - len(shown)
    return {"type": "turn_deliverables",
            "files": [{"path": p, "absolutePath": p, "kind": "content", "operation": "written"}
                      for p in shown],
            **({"omitted": left} if left else {})}


def note_outputs(workspace: Path, session_id: str, marks: dict[str, list[int]],
                 sealed: list[dict], not_sealed: list[dict]) -> None:
    """Keep the mark of each outputs file this turn settled: sealed (an entry of *sealed*
    whose ``path`` is in *marks*) or named in *not_sealed* for a reason that holds while it
    is unchanged (its reason stays the host's newest word for it, so it is not listed again
    until it changes). Drop the marks of files no longer there. A file not read for a
    ``RETRIED`` reason, or read but not sealed after the turn's entry, is not marked: the
    next turn tries it again. Never raises."""
    from core import hive_records
    if not marks:
        return
    try:
        kept = {k: v for k, v in _sealed_marks(workspace, session_id).items() if k in marks}
        rels = [e.get("path") for e in sealed or [] if isinstance(e, dict)]
        rels += [_ws_rel(workspace, n["listed"]) for n in not_sealed or []
                 if isinstance(n, dict) and isinstance(n.get("listed"), str)
                 and n.get("why") not in RETRIED]
        for rel in rels:
            if isinstance(rel, str) and rel in marks:
                kept[rel] = marks[rel]
        d = hive_records.session_dir(workspace, session_id)
        tmp = d / f".tmp-outputs-{secrets.token_hex(4)}"
        tmp.write_text(json.dumps(kept), encoding="utf-8")
        os.replace(tmp, d / SEALED_OUTPUTS)
    except Exception as exc:  # noqa: BLE001 — a mark not kept only seals the file again
        logger.warning("hive_files: outputs marks of %s not kept (%s)", session_id, type(exc).__name__)


def seal_files(workspace: Path, session_id: str, staged: list[tuple[str, str, Path]]) -> list[dict]:
    """Seal each file ``stage_files`` read as a ``file`` entry (its temporary file is moved
    into the record); the sealed entries. Never raises; a temporary file left over is
    removed (``discard_staged``)."""
    from core import hive_records
    out = []
    for ap, rel, tmp in staged:
        try:
            out.append(hive_records.append(workspace, session_id, "file", src=tmp, path=rel, listed=ap))
        except Exception as exc:  # noqa: BLE001 — the record never breaks the turn
            logger.warning("hive_files: %s not sealed for %s (%s)", os.path.basename(ap), session_id,
                           type(exc).__name__)
    discard_staged(staged)
    return out


def discard_staged(staged: list[tuple[str, str, Path]]) -> None:
    """Remove the temporary files of ``staged`` not moved into the record. Never raises."""
    for _ap, _rel, tmp in staged:
        try:
            Path(tmp).unlink(missing_ok=True)
        except OSError:
            pass


# ── host ───────────────────────────────────────────────────────────────────────

def destination(workspace: Path, row: dict) -> tuple[Path, str]:
    """(the Brain's directory here, the run's folder relative to it). The row's Brain,
    or the General Brain when it names none or that Brain is no longer here (a
    directory is never made for a Brain that does not exist: every directory under
    Projects/ reads as a project). Raises brain_sync.SyncError for a bad Brain name."""
    from core import brain_sync
    from core.project_agent import GENERAL_BRAIN
    pa = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    brain = pa.get("brain") if isinstance(pa.get("brain"), str) and pa.get("brain") else GENERAL_BRAIN
    root, _general = brain_sync.brain_root(workspace, brain)
    if not root.is_dir():
        root, _general = brain_sync.brain_root(workspace, GENERAL_BRAIN)
    day = str(row.get("sent_at") or "")[:10] or "undated"
    return root, "/".join((*DELIVERABLES, f"{day}-{row.get('dispatch_id')}"))


def _place_one(ws: Path, row: dict, src: Path, rel: str) -> str:
    from core import brain_sync, hive_evidence
    # nor onto the note: a run does not say what its files are
    if not safe_rel(rel) or rel.split("/")[0].casefold() == hive_evidence.NOTE:
        raise ValueError("not a path that comes back")
    root, folder = destination(ws, row)
    pfd = os.open(str(root.parent), brain_sync._DIR_FLAGS)
    try:
        rfd = brain_sync._open_dir(pfd, root.name, create=False)
    finally:
        os.close(pfd)
    try:
        with open(src, "rb") as data:            # streamed: a deliverable may be large
            brain_sync._write(rfd, f"{folder}/{rel}", data)
    finally:
        os.close(rfd)
    return str((root / folder / rel).relative_to(ws))


def place_pending(row: dict, record_dir: Path) -> None:
    """Place every kept ``file`` entry not placed yet (a failure is tried again on the
    next pull) and remove the kept copy of each one placed. ``placed.json`` =
    ``{seq: {path, listed, local, error}}``, written under the record's lock. Then
    the acceptance screenshots nobody needs any more are cleared (core/hive_evidence). Never raises."""
    from core import hive_evidence, hive_records
    from core.project_registry import get_swarmws
    d = Path(record_dir)
    try:
        with hive_records._Lock(d, ".placed.lock"):
            done = _load(d)
            ws = Path(get_swarmws())
            changed = False
            fresh: list[str] = []
            for e in hive_records._read_manifest(d):
                if e.get("kind") != "file" or (done.get(str(e["seq"])) or {}).get("local"):
                    continue
                src = d / hive_records._name(e["seq"], "file")
                if not src.is_file() or src.is_symlink():
                    continue                     # skipped when taken (over the budget)
                info = {"path": e.get("path"), "listed": e.get("listed"), "local": None, "error": None}
                try:
                    info["local"] = _place_one(ws, row, src, e.get("path"))
                    src.unlink()                 # the copy in the Brain is the one kept
                    fresh.append(info["local"])
                except Exception as exc:  # noqa: BLE001 — one file never stops the pull
                    info["error"] = type(exc).__name__
                    logger.warning("hive_files: %s of %s not placed (%s: %s)", e["seq"],
                                   row.get("dispatch_id"), type(exc).__name__, str(exc)[:120])
                done[str(e["seq"])] = info
                changed = True
            if changed:
                _save_placed(d, done)
                if fresh and row.get("dispatch_id"):
                    # landing a run's files on this host is the product's own decision
                    # (design 2026-11-02-hive-run-decision-record §3)
                    from core import swarm_out_record
                    swarm_out_record.append_quietly(row["dispatch_id"], "product", "place_files",
                                                    f"{len(fresh)} file(s) placed in the Brain")
        list_outputs(row)
        if fresh and row.get("dispatch_id"):
            hive_evidence.sweep(row["dispatch_id"])
    except Exception as exc:  # noqa: BLE001 — the record's state never breaks the pull
        logger.warning("hive_files: placing for %s failed (%s)", row.get("dispatch_id"), type(exc).__name__)


def _save_placed(d: Path, done: dict[str, dict]) -> None:
    tmp = d / f".{PLACED}.{secrets.token_hex(6)}.tmp"
    tmp.write_text(json.dumps(done, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.replace(tmp, d / PLACED)


def list_outputs(row: dict) -> None:
    """List the run's placed files in the Canvas outputs of the session that answers for it
    (``swarm_run.owner_of``; core/session_outputs), each once per session: ``placed.json``
    keeps in ``shown`` who has it. Called after every placement, so a stop in between is made
    up for at the next pull, and when another session takes the run over (it gets them too;
    the one that had them keeps them). A session that was deleted gets no new record. The
    open Canvas reads them at the end of the turn the run's result wakes. Never raises."""
    from core import attention_authority, executors, hive_records, session_outputs, swarm_run
    from core.project_registry import get_swarmws
    try:
        d = hive_records.local_dir(row.get("dispatch_id"))
        owner = swarm_run.owner_of(row)
        if not owner or not d.is_dir():
            return
        with hive_records._Lock(d, ".placed.lock"):
            done = _load(d)
            new = [v for v in done.values() if v.get("local") and owner not in (v.get("shown") or [])]
            if not new or not attention_authority.session_person(owner)[0]:
                return
            ws = Path(get_swarmws())
            events = [{"path": v["local"], "absolutePath": str(ws / v["local"]), "kind": "content",
                       "operation": "written"} for v in new]
            # the pool every write of that record goes through (session_outputs' ordering contract)
            executors.get_pool("canvas_session").submit(session_outputs.record, owner, events).result()
            for v in new:
                v["shown"] = [*(v.get("shown") or []), owner]
            _save_placed(d, done)
    except Exception as exc:  # noqa: BLE001 — a missing Canvas row never breaks the run
        logger.warning("hive_files: listing the files of %s failed (%s)", row.get("dispatch_id"),
                       type(exc).__name__)


def _load(d: Path) -> dict[str, dict]:
    try:
        done = json.loads((d / PLACED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in done.items() if isinstance(v, dict)} if isinstance(done, dict) else {}


def placed(dispatch_id: str) -> list[dict]:
    """``[{path, listed, local, error}]`` of the run's returned files (``local`` and
    ``error`` workspace-relative path / reason, one of them set)."""
    from core import hive_records
    try:
        return list(_load(hive_records.local_dir(dispatch_id)).values())
    except ValueError:
        return []


def returned(dispatch_id: str) -> list[dict]:
    """``[{path, local, sha256}]`` of the run's returned files that are placed here: the path
    each came back as, its workspace-relative place, and the sha256 its record entry carried
    (checked when it was pulled; ``None`` when the manifest no longer has it), so a caller
    can tell whether the copy here is still the bytes the run returned."""
    from core import hive_records
    try:
        return returned_in(hive_records.local_dir(dispatch_id))
    except ValueError:
        return []


def returned_in(d: Path) -> list[dict]:
    """``returned`` of one kept record (a round's: ``hive_records.round_dirs``), in the order
    the files came."""
    from core import hive_records
    sha = {str(e["seq"]): e.get("sha256") for e in hive_records._read_manifest(d)
           if e.get("kind") == "file"}
    return [{"path": v.get("path"), "local": v["local"], "sha256": sha.get(seq)}
            for seq, v in sorted(_load(d).items(), key=lambda x: int(x[0])) if v.get("local")]


def _valid_not_sealed(items: Any) -> list[dict]:
    """The well-formed ``{listed, why[, path]}`` items of a turn entry's ``not_sealed``
    (the Hive wrote them: anything else is dropped, so its file still holds)."""
    from core import hive_records
    out = []
    for x in (items if isinstance(items, list) else [])[:MAX_NOT_SEALED]:
        if isinstance(x, dict) and isinstance(x.get("listed"), str) and x["listed"] \
                and len(x["listed"]) <= hive_records.LISTED_MAX and x.get("why") in NOT_SEALED:
            path = x.get("path")
            out.append({"listed": x["listed"], "why": x["why"],
                        **({"path": path} if isinstance(path, str) and safe_rel(path) else {})})
    return out


def _load_not_sealed(d: Path) -> tuple[int, dict[str, dict]]:
    """(the last seq read, ``{listed: {why, seq[, path]}}``) of ``not-sealed.json``."""
    try:
        got = json.loads((d / NOT_SEALED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0, {}
    if not isinstance(got, dict):
        return 0, {}
    through = got.get("through") if type(got.get("through")) is int else 0
    why = got.get("why") if isinstance(got.get("why"), dict) else {}
    return through, {k: v for k, v in why.items() if isinstance(k, str) and isinstance(v, dict)
                     and v.get("why") in NOT_SEALED and type(v.get("seq")) is int}


def note_not_sealed(record_dir: Path) -> None:
    """Keep the reasons the kept turn entries not read yet give for their listed files not
    sealed: ``not-sealed.json`` = ``{through: the last seq read, why: {listed: {why, seq,
    path?}}}``, ``seq`` the turn entry's, a later turn's reason replacing an earlier one's.
    A file kept without its bytes (over the record's budget) gives ``too_large`` for its
    listed path; a turn kept without its bytes gives none; one whose body
    cannot be read stops the reading there, so the next pull reads it again. Written
    under the record's lock; never raises."""
    from core import hive_records
    d = Path(record_dir)
    try:
        with hive_records._Lock(d, ".not-sealed.lock"):
            through, why = _load_not_sealed(d)
            new = [e for e in hive_records._read_manifest(d) if e["seq"] > through]
            read_to = through
            for e in new:
                if e.get("kind") == "file" and e.get("skipped") and isinstance(e.get("listed"), str):
                    # kept without its bytes (over what the host keeps of a run): the
                    # listed file did not come, and says so
                    why[e["listed"]] = {"why": "too_large", "seq": e["seq"],
                                        **({"path": e["path"]} if isinstance(e.get("path"), str) else {})}
                elif e.get("kind") == "turn" and not e.get("skipped"):
                    p = hive_records._entry_path(d, e)
                    try:
                        body = json.loads(p.read_text(encoding="utf-8")) if p is not None else None
                    except (OSError, ValueError):
                        break                    # read again at the next pull
                    for x in _valid_not_sealed(body.get("not_sealed") if isinstance(body, dict) else None):
                        why[x["listed"]] = {"why": x["why"], "seq": e["seq"],
                                            **({"path": x["path"]} if "path" in x else {})}
                read_to = e["seq"]
            if read_to == through:
                return
            tmp = d / f".{NOT_SEALED_FILE}.{secrets.token_hex(6)}.tmp"
            tmp.write_text(json.dumps({"through": read_to, "why": why}, ensure_ascii=False,
                                      sort_keys=True), encoding="utf-8")
            os.replace(tmp, d / NOT_SEALED_FILE)
    except Exception as exc:  # noqa: BLE001 — the record's state never breaks the pull
        logger.warning("hive_files: reasons of %s not kept (%s)", d.name, type(exc).__name__)


def not_sealed(dispatch_id: str) -> dict[str, str]:
    """``{listed path: reason}`` of the run's listed files whose newest word from its Hive
    is that it did not seal them (``note_not_sealed``). A ``gone`` file that came back in
    any kept ``file`` entry is left out: its bytes came here, so its placement decides. Any
    other reason is left out only when the file came back after it (a newer copy). A file
    matches an entry by the path it was listed by or by its path in the workspace (the
    watcher may name the workspace by its link-resolved form)."""
    from core import hive_records
    try:
        d = hive_records.local_dir(dispatch_id)
    except ValueError:
        return {}
    _through, kept = _load_not_sealed(d)
    if not kept:
        return {}
    came: dict[str, int] = {}                    # listed or path -> newest file entry's seq
    for e in hive_records._read_manifest(d):
        if e.get("kind") == "file" and not e.get("skipped"):   # a skipped one brought no bytes
            for k in (e.get("listed"), e.get("path")):
                if isinstance(k, str):
                    came[k] = max(came.get(k, 0), e["seq"])
    out: dict[str, str] = {}
    for listed, r in kept.items():
        last = max((came.get(k, 0) for k in (listed, r.get("path")) if isinstance(k, str)), default=0)
        if (r["why"] == "gone" and last) or last > r["seq"]:
            continue
        out[listed] = r["why"]
    return out
