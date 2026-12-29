"""Which features a change can touch (design 2026-11-18 §5, refined by
2026-11-23-feature-map-replay-conditions §3).

A target is **reached** when a changed path is under its ``root`` or one of its
``paths`` and is not matched by its ``ignore``, or when it ``needs`` a reached target. A
changed path under no target is **unplaced**: it reaches every target rooted at the repo
root that does not ignore it, and the answer lists it, never "none". A path every target
that would reach it ignores is listed as **ignored**.

Within a target reached by changed paths, each such path selects the features that
``owns`` it, and a feature that owns nothing is always selected. A path no feature owns
selects the target's **core**: the features that own ``REST`` (``**``, whatever no other
feature owns). A target without a core selects every feature for it. Before there was a core
most files of a large map had no owner, so most changes replayed everything; what a core
misses, the replay of every feature before a release finds. A target reached only through
``needs`` selects all its features. A declared ``owns`` prefix missing from the checkout is
listed as **stale** and treated as not declared, and its feature is selected for every path
without an owner, so a moved directory replays more, never less.

A change to the feature folder itself reaches the features whose files changed: a spec its feature, ``features.yaml`` the features whose own entry differs from the one at
*base* (all of them when that cannot be read: no base given, not in git, not valid there),
a target file the target's core, and a file the walks share (a helper, a fixture) each
target's core and the walks that use it (``_uses``); every feature of a target without a core.
With no ``ignore`` and no ``owns`` the answer is the target-level one.

Exports: changed_paths, affected, glob_match, REST.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Iterable

import yaml

from core.feature_map.files import Feature, FeatureMap, _local_imports


#: in a feature's ``owns``: whatever no feature of the target owns by a prefix. A version
#: that does not know it reads a prefix that is not there (stale), so the file stays readable
REST = "**"


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args],  # lifetime: a short local git command; starts no long-lived children
                          capture_output=True, text=True, check=True, timeout=120).stdout


def changed_paths(root: Path, base: str) -> list[str]:
    """Repo-relative paths changed since *base*: committed, staged, unstaged and
    untracked (not ignored)."""
    out = {p for p in _git(root, "diff", "--name-only", "--no-renames", base).splitlines() if p}
    out |= {p for p in _git(root, "ls-files", "--others", "--exclude-standard").splitlines() if p}
    return sorted(out)


def _under(path: str, prefix: str) -> bool:
    prefix = prefix.rstrip("/")
    return not prefix or path == prefix or path.startswith(prefix + "/")


def glob_match(pattern: str, path: str) -> bool:
    """Whether repo-relative *path* matches *pattern*: ``**`` is any number of path
    segments (at least one when it ends the pattern, so ``a/**`` is what is under
    ``a``, not ``a`` itself), ``*`` and ``?`` stay inside one segment; a pattern with neither matches the
    path itself or anything under it. Matched segment by segment (time linear in the
    pattern and path lengths, no backtracking regex), so a planted pattern cannot stall
    the callers' pools."""
    if not any(c in pattern for c in "*?"):
        return _under(path, pattern)
    pat = [p for i, p in enumerate(pattern.strip("/").split("/"))
           if not (p == "**" and i > 0 and pattern.strip("/").split("/")[i - 1] == "**")]
    segs = path.split("/")
    # ok[j]: pattern[:i] matches segs[:j]; one row per pattern segment
    ok = [True] + [False] * len(segs)
    for n, part in enumerate(pat):
        if part == "**" and n == len(pat) - 1:          # trailing: one segment or more
            row, seen = [False], False
            for j in range(1, len(segs) + 1):
                seen = seen or ok[j - 1]
                row.append(seen)
        elif part == "**":
            row, seen = [], False
            for j in range(len(segs) + 1):
                seen = seen or ok[j]
                row.append(seen)
        else:
            row = [False] + [ok[j] and _segment(part, segs[j]) for j in range(len(segs))]
        ok = row
    return ok[len(segs)]


def _segment(part: str, seg: str) -> bool:
    """One segment against ``*`` / ``?`` wildcards, by dynamic programming."""
    cur = [True] + [False] * len(seg)
    for c in part:
        if c == "*":
            nxt, seen = [], False
            for j in range(len(seg) + 1):
                seen = seen or cur[j]
                nxt.append(seen)
        else:
            nxt = [False] + [cur[j] and (c == "?" or c == seg[j]) for j in range(len(seg))]
        cur = nxt
    return cur[len(seg)]


def _entries_at(root: Path | None, base: str | None, path: str) -> dict[str, Any] | None:
    """{feature id: its entry} of ``features.yaml`` at commit *base*, None when unreadable."""
    if root is None or not base:
        return None
    try:
        doc = yaml.safe_load(_git(root, "show", f"{base}:{path}"))
        return {f["id"]: dict(f) for f in doc["features"]}
    except (OSError, subprocess.SubprocessError, yaml.YAMLError, KeyError, TypeError, ValueError):
        return None


def _uses(fmap: FeatureMap, feature: Feature, rel: str) -> bool:
    """Whether *feature*'s walk uses *rel*, a file of the feature folder: its spec imports it
    (a helper's imports too), starts in a state set up from it, or says its name (a scripted
    reply, a stubbed answer). A spec that cannot be read counts as using it."""
    if not feature.spec:
        return False
    spec = fmap.folder / feature.spec
    try:
        text = spec.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return True
    if any(p == (fmap.folder / rel).resolve() for p in _local_imports(fmap.folder, spec)):
        return True
    # a state names the script that fills it; what lies beside the script is its data
    parts = Path(rel).parts
    source = "/".join(parts[:2]) + "/" if len(parts) > 2 else rel
    states = [name for name, st in fmap.targets[feature.target].start_states.items()
              if any(source in arg for argv in st.setup for arg in argv)
              or st.fixture and (_under(rel, st.fixture) or st.fixture.startswith(source))]
    if states:
        return any(re.search(rf"@start:{re.escape(name)}(?![\w-])", text) for name in states)
    return re.search(rf"(?<![\w-]){re.escape(Path(rel).name.split('.')[0])}(?![\w-])", text) is not None


def affected(fmap: FeatureMap, changed: Iterable[str], *,
             root: Path | str | None = None,
             folder_rel: str | None = None,
             folder_changes: Iterable[str] = (),
             base: str | None = None) -> dict[str, Any]:
    """``{"targets", "features", "unplaced", "ignored", "stale", "why"}``. *root* is the
    checkout the paths belong to; a declared ``owns`` prefix missing from it is stale
    (without a root every prefix counts as present). *folder_rel* is the feature folder's
    repo-relative path when it lives in the repo; *folder_changes* are folder-relative
    paths changed outside the repo's diff (a Brain-home folder's files modified during a
    run). *base*: the commit *changed* is counted from."""
    changed = sorted(set(changed))
    reached: dict[str, str] = {}
    by_path: dict[str, list[str]] = {}          # target id -> changed paths that reached it
    features: dict[str, str] = {}
    cores = {f.target for f in fmap.features if REST in f.owns}
    by_file: set[str] = set()                   # targets whose own file changed
    unplaced: list[str] = []
    ignored: list[str] = []
    folder = (folder_rel or "").rstrip("/")
    by_spec = {f.spec: f.id for f in fmap.features if f.spec}
    root_path = Path(root) if root is not None else None

    def folder_file(rel: str) -> None:
        if rel in by_spec:
            features.setdefault(by_spec[rel], f"its spec {rel} changed")
        elif rel == "features.yaml":
            was = _entries_at(root_path, base, f"{folder}/{rel}") if folder else None
            for f in fmap.features:
                if was is None or was.get(f.id) != f.raw:
                    features.setdefault(f.id, "features.yaml changed" if was is None
                                        else "its entry in features.yaml changed")
        elif rel.startswith("targets/") and rel.endswith(".yaml"):
            tid = rel[len("targets/"):-len(".yaml")]
            if tid in fmap.targets:
                reached.setdefault(tid, f"its target file {rel} changed")
                by_file.add(tid)
        else:
            for f in fmap.features:
                if f.target not in cores or REST in f.owns or _uses(fmap, f, rel):
                    features.setdefault(f.id, f"{rel} in the feature folder changed")

    def reach_from(path: str, targets: list, unplaced_path: bool) -> bool:
        """Reach each of *targets* *path* is not ignored by; False when all ignore it."""
        hit = False
        for t in targets:
            if any(glob_match(g, path) for g in t.ignore):
                continue
            reached.setdefault(t.id, f"{path} is under no target, and {t.id} is rooted at "
                                     "the repo root" if unplaced_path
                               else f"{path} is under {t.root or t.paths[0]}")
            by_path.setdefault(t.id, []).append(path)
            hit = True
        return hit

    for rel in sorted(set(folder_changes)):
        folder_file(rel)
    roots = [t for t in fmap.targets.values() if not t.root]
    for path in changed:
        if folder and _under(path, folder):
            folder_file(path[len(folder) + 1:])
            continue
        under = [t for t in fmap.targets.values()
                 if t.root and _under(path, t.root) or any(_under(path, p) for p in t.paths)]
        if under:
            if not reach_from(path, under, False):
                ignored.append(path)
        elif roots and all(any(glob_match(g, path) for g in t.ignore) for t in roots):
            ignored.append(path)
        else:
            unplaced.append(path)
            reach_from(path, roots, True)
    # a target that needs a reached target is reached too
    grew = True
    while grew:
        grew = False
        for t in fmap.targets.values():
            if t.id not in reached and any(n in reached for n in t.needs):
                reached[t.id] = f"it needs {next(n for n in t.needs if n in reached)}"
                grew = True
    via_needs = {t.id for t in fmap.targets.values() if any(n in reached for n in t.needs)}

    stale: list[dict[str, str]] = []
    live: dict[str, tuple[str, ...]] = {}
    for f in fmap.features:
        keep = []
        for prefix in f.owns:
            if prefix == REST or root_path is None or (root_path / prefix).exists():
                keep.append(prefix)
            else:
                stale.append({"feature": f.id, "path": prefix})
        live[f.id] = tuple(keep)
    unowned_by_target = {
        tid: [p for p in paths if not any(_under(p, o) for g in fmap.features
                                          if g.target == tid for o in live[g.id])]
        for tid, paths in by_path.items()}
    moved = {s["feature"] for s in stale}
    for f in fmap.features:
        if f.target not in reached or f.id in features:
            continue
        paths = by_path.get(f.target)
        cored, own_file = f.target in cores, f.target in by_file
        if f.target in via_needs or (not cored and (own_file or not paths)):
            features[f.id] = f"its target {f.target} is reached: {reached[f.target]}"
        elif not live[f.id]:
            features[f.id] = (f"its target {f.target} is reached "
                              f"({paths[0] if paths else reached[f.target]}) and it owns nothing")
        else:
            mine = next((p for p in paths or () if any(_under(p, o) for o in live[f.id])), None)
            if mine is not None:
                features[f.id] = f"it owns {mine}"
                continue
            unowned = unowned_by_target.get(f.target) or []
            if unowned and (REST in live[f.id] or not cored or f.id in moved):
                features[f.id] = f"{unowned[0]} is owned by no feature of {f.target}"
            elif own_file and REST in live[f.id]:
                features[f.id] = f"its target {f.target} is reached: {reached[f.target]}"
    return {"targets": sorted(reached), "features": [f.id for f in fmap.features
                                                       if f.id in features],
            "unplaced": unplaced, "ignored": ignored, "stale": stale,
            "why": {**{f"target:{k}": v for k, v in reached.items()}, **features}}
