"""Code-tree and delivery-tree identity for Pipeline v1 (v13 §A3.7).

Public symbols:
- ``build_code_trees`` — ask an injected tree writer for each repo's code tree.
- ``build_delivery_trees`` — bind each repo's delivery tree: its code tree, unchanged.
- ``check_lg3`` — prove the delivery tree equals the code tree (no extra path).
- ``reserved_dir`` — the run's ``.aidlc/deliverables/<run id>/``, never part of a tree.
- ``TreeError`` — malformed inputs or tree-writer output.

A run's REPORT stays in the run's own records (``.artifacts/runs/<id>/REPORT.md`` and
the render event's blob): it is never committed into a repository the run lands in. The
reserved directory stays out of every code tree, so nothing of a run's own files is
committed; earlier runs' landings left their REPORT there, and those files stay as they
are.

The module performs no git or filesystem I/O. Cycle 4 injects the real temporary-index
writer; cycle-1 tests inject deterministic fakes.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from core.run_protocol.identifiers import IdentifierError, validate_run_id

TreeWriter = Callable[[str, tuple[str, ...], Mapping[str, bytes]], str]
TreeDiffer = Callable[[str, str, str], list[dict[str, Any]]]
ReservedLister = Callable[[str, str], list[str]]
RESERVED_TEMPLATE = ".aidlc/deliverables/{run_id}/"


class TreeError(ValueError):
    """Tree inputs or an injected tree operation violate the protocol."""


def reserved_dir(run_id: str) -> str:
    """The run's reserved directory: excluded from its code tree, written by nobody."""
    try:
        run_id = validate_run_id(run_id)
    except IdentifierError as exc:
        raise TreeError(str(exc)) from exc
    return RESERVED_TEMPLATE.format(run_id=run_id)


def _repos(repos: Mapping[str, str]) -> list[tuple[str, str]]:
    if not isinstance(repos, Mapping) or not repos:
        raise TreeError("repos must be a non-empty mapping")
    out = []
    for name, root in sorted(repos.items()):
        if not isinstance(name, str) or not name:
            raise TreeError("repo name must be non-empty")
        if not isinstance(root, str) or not root:
            raise TreeError(f"repo {name!r} root must be non-empty")
        out.append((name, root))
    return out


def _tree(value: Any, repo: str) -> str:
    if not isinstance(value, str) or len(value) != 40 or any(
        c not in "0123456789abcdef" for c in value
    ):
        raise TreeError(f"repo {repo!r} returned an invalid git tree id")
    return value


def _reserved_empty(repos: Mapping[str, str], run_id: str,
                    list_reserved: ReservedLister) -> str:
    reserved = reserved_dir(run_id)
    items = {name: list_reserved(root, reserved) for name, root in _repos(repos)}
    dirty = {name: paths for name, paths in items.items() if paths}
    if dirty:
        raise TreeError(f"reserved delivery directory is not empty: {dirty}")
    return reserved


def build_code_trees(
    repos: Mapping[str, str], run_id: str, write_tree: TreeWriter,
    list_reserved: ReservedLister,
) -> dict[str, str]:
    """Build every repo's code tree, excluding this run's reserved directory.

    ``write_tree(root, excludes, overlays)`` must behave like a temporary git index:
    the worktree's index with its tracked files as on disk (what git was told; an
    untracked file nobody added is not part of the change), exclude every listed
    repo-relative path, overlay the supplied bytes, then return ``git write-tree``. No
    caller may substitute a diff for it.
    """
    excluded = (_reserved_empty(repos, run_id, list_reserved),)
    return {
        name: _tree(write_tree(root, excluded, {}), name)
        for name, root in _repos(repos)
    }


def build_delivery_trees(
    repos: Mapping[str, str],
    run_id: str,
    code_trees: Mapping[str, str],
    report: bytes,
    report_sha: str,
    list_reserved: ReservedLister,
) -> dict[str, dict[str, str]]:
    """Bind each repo's delivery: its code tree as it is, and the rendered REPORT's sha.

    Returns per repo ``{code_tree, delivery_tree, report_sha}`` with ``delivery_tree ==
    code_tree``; these are the values bound into ``land_intent`` and authorization. The
    REPORT is not added to any tree: it stays in the run's records. ``report_sha`` is
    supplied by the render event and must match the bytes, so the authorization still
    names the REPORT the person was shown.
    """
    import hashlib

    if not isinstance(report, bytes):
        raise TreeError("report must be bytes")
    actual = hashlib.sha256(report).hexdigest()
    if actual != report_sha:
        raise TreeError("report bytes do not match render event sha")
    expected_names = {name for name, _ in _repos(repos)}
    if set(code_trees) != expected_names:
        raise TreeError("code_trees must contain exactly the repos being delivered")
    _reserved_empty(repos, run_id, list_reserved)
    out: dict[str, dict[str, str]] = {}
    for name, _root in _repos(repos):
        code = _tree(code_trees[name], name)
        out[name] = {"code_tree": code, "delivery_tree": code, "report_sha": report_sha}
    return out


def check_lg3(
    *,
    repo: str,
    run_id: str,
    binding: Mapping[str, str],
    rendered_report_sha: str,
    diff_trees: TreeDiffer,
) -> tuple[bool, str]:
    """Check LG-3: the delivery tree is the code tree, with no extra path.

    ``diff_trees(repo, code_tree, delivery_tree)`` returns entries shaped as
    ``{status, path, ...}``; any entry (an added REPORT, another file, a delete, a
    rename, a mode-only edit), a differing tree id, or a REPORT sha that is not the
    render event's fails.
    """
    required = {"code_tree", "delivery_tree", "report_sha"}
    if not isinstance(binding, Mapping) or not required <= set(binding):
        return False, "LG-3: incomplete tree binding"
    try:
        code = _tree(binding["code_tree"], repo)
        delivery = _tree(binding["delivery_tree"], repo)
        reserved_dir(run_id)
    except TreeError as exc:
        return False, f"LG-3: {exc}"
    if binding["report_sha"] != rendered_report_sha:
        return False, "LG-3: report sha differs from the render event"
    try:
        changes = diff_trees(repo, code, delivery)
    except Exception as exc:  # adapter failure is a failed guard, never a pass
        return False, f"LG-3: tree diff failed ({type(exc).__name__})"
    if not isinstance(changes, list):
        return False, "LG-3: invalid tree diff"
    if changes:
        shown = ", ".join(
            f"{c.get('status')} {c.get('path')}" if isinstance(c, Mapping) else "invalid entry"
            for c in changes[:5])
        more = f" and {len(changes) - 5} more" if len(changes) > 5 else ""
        return False, ("LG-3: delivery tree differs from the code tree by "
                       f"{len(changes)} path(s): {shown}{more}")
    if code != delivery:
        return False, "LG-3: delivery tree id differs from the code tree"
    return True, "LG-3: delivery tree equals the code tree"


def check_all_lg3(
    *,
    repos: Mapping[str, str],
    run_id: str,
    bindings: Mapping[str, Mapping[str, str]],
    rendered_report_sha: str,
    diff_trees: TreeDiffer,
) -> tuple[bool, dict[str, str]]:
    """Evaluate LG-3 independently for every repo in a multi-repo delivery."""
    names = {name for name, _ in _repos(repos)}
    if set(bindings) != names:
        return False, {"*": "LG-3: bindings must contain exactly every delivered repo"}
    details = {
        name: check_lg3(
            repo=root, run_id=run_id, binding=bindings[name],
            rendered_report_sha=rendered_report_sha, diff_trees=diff_trees,
        )
        for name, root in _repos(repos)
    }
    return all(ok for ok, _ in details.values()), {
        name: reason for name, (_, reason) in details.items()
    }
