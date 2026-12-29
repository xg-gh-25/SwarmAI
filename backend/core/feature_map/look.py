"""The pages of an application, looked at after a replay (``core.first_look``).

A replay already takes a picture at the end of every walk. When the change it was run for
touched UI files, the pages of the walks that show those files are looked at, one look per
feature's page: the end picture of each of its walks in the large window, and one in the small
one where the replay ran it there. The daemon never runs a replay, so this runs in the CLI's process (``scripts.feature_map``)
after the results are recorded: it can neither change nor lose one.

**UI files** are what the repository's own map says: the changed paths under the ``root`` of a
target of kind ``web`` that it does not ignore. What such a target only runs on (its ``paths``)
is no page. A UI file is shown by the walks of the features that ``owns`` it, and by those that
own nothing (they may show anything); one no such feature is left for is ``no_walk``. Each page
answers for its own files: a page that was not replayed, or edited after its look, says so
beside the ones that were looked at (``_covering``).

**Before** is the newest passing result of the same walk recorded before this change
(``ledger.of_change`` tells them apart); its pictures are read before the replay is recorded,
since recording sweeps old evidence. A page whose pictures are the same bytes as before is
``same_picture``: the change does not show there, and nothing an earlier look found is left.

A row's ``saw`` is the ledger keys (walk and window) its pictures are of: what an earlier look
found is closed only by one that saw the same (``look_facts.merged``).

Rows go to ``core.look_facts`` under the session that ran the replay and, in a pipeline run,
under the run, where TEST reads them (``run_pages``).

Public: ``ui_files``, ``plan``, ``Before``, ``after_replay``, ``run_pages``, ``of_turn``.
"""
from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from core import first_look, look_facts
from core.feature_map import files, ledger, reach
from core.first_look import Picture, not_looked

logger = logging.getLogger(__name__)

MAX_WALKS = 4                       # pictures of one page: its walks in the large window


def ui_files(fmap: files.FeatureMap, changed: Iterable[str]) -> list[str]:
    """The repo-relative *changed* paths that are UI files (module doc)."""
    web = [t for t in fmap.targets.values() if t.kind == "web"]
    folder = files.REPO_FOLDER.rstrip("/") + "/"
    return sorted(p for p in set(changed) if not p.startswith(folder) and any(
        reach._under(p, t.root) and not any(reach.glob_match(g, p) for g in t.ignore) for t in web))


def plan(fmap: files.FeatureMap, ui: Sequence[str], root: Path) -> tuple[list[files.Feature], list[str]]:
    """``(features whose page shows a file of *ui*, the files no walk shows)``."""
    web = {t.id for t in fmap.targets.values() if t.kind == "web"}
    walks = [f for f in fmap.features if f.spec and f.target in web]
    live = {f.id: [o for o in f.owns if o == reach.REST or (Path(root) / o).exists()] for f in walks}
    shown, unshown = set(), []
    for p in ui:
        mine = [f.id for f in walks if not live[f.id] or any(reach._under(p, o) for o in live[f.id])
                or (reach.REST in live[f.id] and _unowned(fmap, p))]
        shown.update(mine)
        if not mine:
            unshown.append(p)
    return [f for f in walks if f.id in shown], unshown


def _unowned(fmap: files.FeatureMap, path: str) -> bool:
    """No feature owns *path* by a prefix: it is the core's (``reach.REST``)."""
    return not any(reach._under(path, o) for f in fmap.features for o in f.owns)


def _end_picture(row: Mapping[str, Any]) -> Optional[bytes]:
    """The last picture a walk's result kept."""
    shots = [p for p in row.get("evidence_files") or [] if str(p).lower().endswith(".png")]
    try:
        return Path(shots[-1]).read_bytes() if shots else None
    except OSError:                     # swept since
        return None


class Before:
    """The earlier pictures of *features*' walks, read when this is made."""

    def __init__(self, rows: Sequence[Mapping[str, Any]], features: Iterable[files.Feature], *,
                 run: Optional[str], session: Optional[str], checkout: str, commits: Iterable[str],
                 since: Optional[float] = None):
        wanted, self.pictures = {f.id for f in features}, {}
        newest: dict[str, Mapping[str, Any]] = {}
        for r in rows:
            if r.get("feature") in wanted and r.get("result") == "pass" and r.get("trigger") != "base" \
                    and not ledger.of_change(r, run=run, session=session, checkout=checkout,
                                             commits=frozenset(commits), since=since):
                newest[str(r.get("key"))] = r
        for key, r in newest.items():
            data = _end_picture(r)
            if data:
                self.pictures[key] = data


def commits_since(root: Path, base: Optional[str]) -> list[str]:
    if not base:
        return []
    try:
        return reach._git(Path(root), "rev-list", f"{base}..HEAD").split()
    except (OSError, subprocess.SubprocessError):
        return []


def _kept_before(looks: Sequence[Mapping[str, Any]], shown: Iterable[str]) -> list[Picture]:
    """The earlier pictures the page's last look had, while they are kept: those of the states
    *shown* now (an earlier look may have had the small window's, and this replay not)."""
    labels = set(shown)
    for r in reversed(looks):
        named = [p for p in r.get("pictures") or [] if p.get("before")]
        if r.get("looked") and named:
            found = [(p, first_look.picture_file(str(r.get("key")), str(p.get("name"))))
                     for p in named if p.get("label") in labels]
            try:
                return [Picture(str(p.get("label")), f.read_bytes()) for p, f in found if f]
            except OSError:             # swept since
                return []
    return []


def _job(results: Sequence[Mapping[str, Any]], before: Before, request: str, page_for: str,
         looks: Sequence[Mapping[str, Any]] = ()):
    """The look at one feature's page from its recorded *results*: a callable, or why none.
    *looks*: the page's earlier rows of this work, whose earlier pictures are used when the
    ledger's were swept by the first replay of the change."""
    passed = [r for r in results if r.get("result") in ("pass", "flaky")]
    if not passed:
        here = all(r.get("reason") == "runtime unavailable" for r in results)
        return not_looked("cannot_replay" if here else "not_run", str(results[0].get("error") or ""))
    large = [r for r in passed if r.get("project") not in ledger.LATER_WINDOWS][:MAX_WALKS]
    small = [r for r in passed if r.get("project") in ledger.LATER_WINDOWS]
    state = {walk: n + 1 for n, walk in enumerate(dict.fromkeys(r.get("walk") for r in [*large, *small]))}
    # the first walk that ran there: for a change only those about the window's size do
    small = sorted(small, key=lambda r: state[r.get("walk")])[:1]
    now, old, saw = [], [], []
    # a walk's title says what its page is meant to show: the look gets a number instead
    for n, r in enumerate([*large, *small]):
        label = f"state {state[r.get('walk')]}, {'large' if n < len(large) else 'small'} window"
        data = _end_picture(r)
        if data:
            now.append(Picture(label, data))
            saw.append(str(r.get("key")))
        was = before.pictures.get(str(r.get("key")))
        if was:
            old.append(Picture(label, was))
    if not now:
        return not_looked("no_picture")
    if [p.data for p in now] == [p.data for p in old]:
        return {**not_looked("same_picture"), "saw": saw}
    old = old or _kept_before(looks, [p.label for p in now])
    return lambda: {**first_look.look(now, before=old, request=request, page_for=page_for), "saw": saw}


def _page(f: files.Feature, main: str) -> dict[str, Any]:
    return {"id": f"walk:{main}:{f.id}", "page": f.title, "root": main}


def _covering(fmap: files.FeatureMap, ui: Sequence[str], root: Path, main: str,
              rows: Sequence[Mapping[str, Any]], covered: Callable[[files.Feature, Mapping[str, Any]], bool],
              ) -> list[dict[str, Any]]:
    """The rows that answer for *ui*: of each page that shows one of its files, what *rows* has,
    then ``not_replayed`` when that is nothing or its latest does not count (*covered*); then
    the files no walk shows."""
    features, unshown = plan(fmap, ui, root)
    out: list[dict[str, Any]] = []
    for f in features:
        page = _page(f, main)
        mine = [dict(r) for r in rows if r.get("id") == page["id"]]
        out += mine
        if not mine or not covered(f, mine[-1]):
            out.append({**not_looked("not_replayed"), **page})
    if unshown:
        out.append({**not_looked("no_walk"), "id": f"files:{main}", "page": unshown[0],
                    "more": len(unshown) - 1, "root": main})
    return out


def _edited_since(fmap: files.FeatureMap, f: files.Feature, ui: Sequence[str], root: Path, at: float) -> bool:
    """Whether one of *ui* that *f* shows was written after *at*."""
    mine = [p for p in ui if not f.owns or any(reach._under(p, o) for o in f.owns)
            or (reach.REST in f.owns and _unowned(fmap, p))]
    return any(_newer(str(Path(root) / p), at) for p in mine)


def after_replay(*, fmap: files.FeatureMap, root: Path, main: str, ui: Sequence[str],
                 results: Sequence[Mapping[str, Any]], before: Before, owners: Sequence[str],
                 request: str = "", page_for: str = "", tree: Optional[str] = None) -> list[dict[str, Any]]:
    """Look at the pages of the replayed *results* (ledger rows) that show *ui* and record a row
    for each under *owners* (a session, then the run when there is one). Returns the rows that
    answer for all of *ui* (``_covering``). *main*: the main checkout, the repository's name for
    every worktree of it."""
    if not ui:
        return []
    of: dict[str, list[Mapping[str, Any]]] = {}
    for r in results:
        of.setdefault(str(r.get("feature")), []).append(r)
    known = look_facts.read(owners[-1]) if owners else []
    replayed = [f for f in plan(fmap, ui, root)[0] if f.id in of]
    jobs = []
    for f in replayed:
        job = _job(of[f.id], before, request, page_for,
                   [r for r in known if r.get("id") == _page(f, main)["id"]])
        jobs.append(job if callable(job) else (lambda job=job: job))
    rows = [{**r, **_page(f, main), "tree": tree}
            for f, r in zip(replayed, first_look.look_all(jobs, first_look.WAIT_S))]
    for owner in owners:
        look_facts.note(owner, rows)
    now = time.time()
    rows = [{**r, "at": now} for r in rows]
    ids = {r["id"] for r in rows}
    others = {r["id"]: r for r in known if r.get("id") not in ids}
    return _covering(fmap, ui, root, main, [*others.values(), *rows],
                     (lambda _f, r: r.get("tree") == tree) if tree else
                     (lambda f, r: not _edited_since(fmap, f, ui, root, float(r.get("at") or 0))))


# ── a pipeline run's TEST ────────────────────────────────────────────────────

def run_pages(fmap: files.FeatureMap, *, run_id: str, root: Path, main: str, changed: Iterable[str],
              tree: str) -> list[dict[str, Any]]:
    """The run's pages as its record has them (``look_facts.merged``): what its replays looked
    at; a page last looked at on an older tree is marked as changed since."""
    ui = ui_files(fmap, changed)
    return look_facts.merged(_covering(fmap, ui, root, main, look_facts.read(run_id),
                                       lambda _f, r: r.get("tree") == tree)) if ui else []


# ── a chat turn that changed an application's pages ──────────────────────────

def _map_of(root: str) -> Optional[files.FeatureMap]:
    folder = Path(root) / files.REPO_FOLDER
    if not (folder / "features.yaml").is_file():
        from core.project_registry import get_swarmws
        from core.repo_changes import _bindings
        from core.turn_changes import _main_checkout
        bound = _bindings().get(_main_checkout(root))
        found = files.location(Path(str(get_swarmws())) / "Projects" / bound[1], bound[0], Path(root))[0] \
            if bound else None
        if found is None:
            return None
        folder = found
    try:
        return files.load_folder(folder)
    except files.FeatureMapError:
        return None                     # said by whoever replays


def of_turn(code: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
            session: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The rows that answer for the UI files among *code* (``turn_changes`` rows; ``landed`` on
    those of a landing): of each page what the turn's own *rows* have, else its latest look in
    the *session* (a turn that only lands what an earlier one looked at)."""
    from core.canvas_session import _repo_root
    from core.turn_changes import _main_checkout
    by_root: dict[str, list[Mapping[str, Any]]] = {}
    for f in code:
        path = str(f.get("absolutePath") or "")
        root = _repo_root(os.path.dirname(path)) if os.path.isabs(path) else None
        if root:
            by_root.setdefault(root, []).append(f)
    ids = {r.get("id") for r in rows}
    use = [*{r.get("id"): r for r in session if r.get("id") not in ids}.values(), *rows]
    out = []
    for root, changed in sorted(by_root.items()):
        fmap = _map_of(root)
        ui = ui_files(fmap, [str(f.get("path")) for f in changed]) if fmap else []
        if ui:
            here = [str(f.get("path")) for f in changed if not f.get("landed")]     # a landing writes them anew
            out += _covering(fmap, ui, Path(root), _main_checkout(root), use, lambda f, r: not _edited_since(
                fmap, f, [p for p in ui if p in here], Path(root), float(r.get("at") or 0)))
    return out


def _newer(path: str, at: float) -> bool:
    try:
        return os.stat(path).st_mtime > at
    except OSError:
        return False
