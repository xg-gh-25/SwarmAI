"""A Brain's own local checkout as a binding.

``artifact_cli bind --local <path>`` reads the user's checkout in place
(``core.code_intel.local_roots``). The rest of a Brain finds its repositories in
``bindings.yaml``: the Project Agent's facts and checks (``core.project_agent.repo_roots``),
the Hive task's repositories (``core.task_spec``) and P6's asset list. So the checkout is
also recorded there, as a binding whose ``worktree`` is the checkout and whose ``clone``
is its ``origin`` (the path itself when it has none: a Hive cannot clone it then, and
admission says so). ``core.ddd_bindings.bind_project`` treats such a binding as bound in
place and never clones over it.

What the repository is (its ``kind``) and how it takes delivery (its ``delivery_contract``)
is decided here, once, from the code host profile its clone host matches
(``core.code_host_profiles``); every reader reads the stored values, so a binding already
written never changes. Right after ``record`` writes the file, the Brain's toolchain is
brought to its class (``SwarmWorkspaceManager.sync_internal_provisioning``: an internal
binding gets the internal skills and gates it lacks, and its unmodified copies follow the
toolkit, ``core.internal_provisioning``).

Both writes keep the file as the person wrote it: its comments, order and layout stay, and only
the new binding (``record``) or the one ``worktree`` line (``set_worktree``) changes
(``_edit_in_place``). Re-dumping the parsed YAML would drop every comment, and a Brain's
``bindings.yaml`` carries its decisions in them. Only a layout the edit cannot place itself in
(a flow-style list, say) is written out whole, with a warning that its comments are gone.

Public: ``record(project_dir, root) -> repo name``, ``set_worktree(project_dir, repo, root)``.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger(__name__)

BINDINGS = "bindings.yaml"
_GIT_TIMEOUT_S = 10


def _git(root: Path, *args: str) -> Optional[str]:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,  # lifetime: a short local git command; starts no long-lived children
                           timeout=_GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = r.stdout.strip()
    return out if r.returncode == 0 and out else None


def binding_for(root: Path, repo: str) -> dict[str, Any]:
    """The binding entry for the checkout *root* named *repo*: its ``kind`` and delivery
    contract from the code host profile of its clone address, its ``branch`` the
    checkout's. Raises ``code_host_profiles.ProfileError`` (a ``ValueError``) when a
    profile file cannot be used."""
    from core.code_host_profiles import match
    origin = _git(root, "remote", "get-url", "origin")
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") or "main"
    clone = origin or str(root)
    profile = match(clone)
    t = profile.delivery_contract
    contract: dict[str, Any] = {"remote_kind": t.remote_kind}
    if t.build_system != "none":     # left out like before when it is the default
        contract["build_system"] = t.build_system
    contract["branch"] = branch
    return {"repo": repo, "kind": profile.kind, "clone": clone, "worktree": str(root),
            "delivery_contract": contract}


def record(project_dir: Path, root: Path) -> str:
    """Record the checkout *root* in *project_dir*'s bindings.yaml (once: a binding
    whose worktree is *root* already is left as it is) and return its repo name. The
    name is the folder's, suffixed when another binding has it. The file is backed up
    before it is rewritten. Then, whether written now or before, the Brain's toolchain
    is brought to its class (``provision``), so binding again heals a missed install."""
    name = _record(Path(project_dir), Path(root))
    provision(Path(project_dir))
    return name


def provision(project_dir: Path) -> dict[str, Any]:
    """Install what the Brain's class needs (``sync_internal_provisioning``, which copies
    what is missing, refreshes unmodified copies and keeps edited ones) and say so on
    stderr, one JSON line, as the bind CLI reports: ``{"toolchain": {...}}`` for an
    internal Brain, its ``provisioned`` lines naming each copy made, refreshed or kept
    (``core.internal_provisioning``) and ``missing`` naming any internal skill or gate the
    Brain still lacks (this install has no copy of it), and a ``{"warning": ...}`` line
    when the install failed, a copy could not be checked or refreshed, or something is
    left missing. Every
    bind runs it (``record``; ``ddd_bindings.bind_project`` for bindings written by
    hand). A failure never undoes a binding: binding again retries. Returns
    ``{"classification", "provisioned", "missing"[, "error"]}``."""
    project_dir = Path(project_dir)
    out: dict[str, Any] = {"classification": None, "provisioned": [], "missing": []}
    try:
        from core.swarm_workspace_manager import swarm_workspace_manager
        out.update(swarm_workspace_manager.sync_internal_provisioning_blocking(
            project_dir.name, str(project_dir.parent.parent)))
    except Exception as e:  # noqa: BLE001 — reported; the binding stands
        out["error"] = f"{type(e).__name__}: {e}"
        logger.warning("local_binding: the toolchain of %s was not installed (%s); bind "
                       "again to retry", project_dir.name, out["error"])
    if out["classification"] is None:       # the install failed before it classified
        from core.ddd_bindings import classify_project
        out["classification"] = classify_project(project_dir)
    if out["classification"] == "internal":
        from core.swarm_workspace_manager import internal_toolchain_missing
        out["missing"] = internal_toolchain_missing(project_dir)
    if out["classification"] == "internal":
        _say({"toolchain": out})
    from core.internal_provisioning import failures
    failed = failures(out["provisioned"])
    if "error" in out or out["missing"] or failed:
        _say({"warning": f"the internal toolchain of {project_dir.name} is not complete"
              + (f" ({out['error']})" if "error" in out else "")
              + (f"; missing: {', '.join(out['missing'])}" if out["missing"] else "")
              + (f"; failed: {', '.join(failed)}" if failed else "")
              + "; bind again once it is available"})
    return out


def _say(payload: dict[str, Any]) -> None:
    import json
    import sys
    print(json.dumps(payload, default=str), file=sys.stderr)


def _record(project_dir: Path, root: Path) -> str:
    root = root.resolve()
    p = project_dir / BINDINGS
    doc: dict[str, Any] = {}
    if p.is_file():
        loaded = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{BINDINGS} is not a mapping")
        doc = loaded
    rows = doc.get("bindings") if isinstance(doc.get("bindings"), list) else []
    for b in rows:
        if isinstance(b, dict) and b.get("worktree") \
                and Path(str(b["worktree"])).expanduser().resolve() == root:
            return str(b.get("repo"))
    names = {str(b.get("repo")) for b in rows if isinstance(b, dict)}
    name = root.name
    while name in names:
        name += "-local"
    entry = binding_for(root, name)
    doc["bindings"] = [*rows, entry]
    text = None
    if p.is_file():
        shutil.copy2(p, p.with_name(BINDINGS + ".bak"))
        text = _append_binding(p.read_text(encoding="utf-8"), entry)
    _replace_checked(p, doc, text)
    return name


_TOP_KEY = re.compile(r"^[A-Za-z_][\w.-]*\s*:")


def _list_block(lines: list[str]) -> Optional[tuple[int, int, str]]:
    """Where the block list under the top-level ``bindings:`` key is: (first line after the
    key, the line after its last item, the items' indent), or None when the file has no such
    block list (no key, or a flow-style ``bindings: [...]``). The block ends at the next
    top-level key, the comment lines right above that key staying with it."""
    start = next((i for i, line in enumerate(lines) if re.match(r"^bindings\s*:\s*(#.*)?$", line)), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if _TOP_KEY.match(lines[i])), len(lines))
    while end > start + 1 and (lines[end - 1].startswith("#") or not lines[end - 1].strip()):
        end -= 1
    first = next((line for line in lines[start + 1:end] if line.lstrip().startswith("- ")), None)
    indent = first[: len(first) - len(first.lstrip())] if first else ""
    return start + 1, end, indent


def _append_binding(text: str, entry: dict[str, Any]) -> Optional[str]:
    """*text* with *entry* added as the last item of its ``bindings`` list and nothing else
    changed, or None when the list is not a block list it can add to."""
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    item = yaml.safe_dump([entry], sort_keys=False, allow_unicode=True)
    if not any(re.match(r"^bindings\s*:", line) for line in lines):
        return "".join(lines) + "bindings:\n" + item
    found = _list_block(lines)
    if found is None:
        return None
    _, end, indent = found
    block = "".join(indent + line if line.strip() else line for line in item.splitlines(keepends=True))
    return "".join(lines[:end]) + block + "".join(lines[end:])


def _set_line(text: str, repo: str, key: str, value: str) -> Optional[str]:
    """*text* with the ``key:`` line of the binding *repo* set to *value* (added under its
    ``repo:`` line when it has none), or None when that binding is not a block item."""
    lines = text.splitlines(keepends=True)
    found = _list_block(lines)
    if found is None:
        return None
    begin, end, indent = found
    head = re.compile(rf"^{re.escape(indent)}- repo\s*:\s*['\"]?{re.escape(repo)}['\"]?\s*(#.*)?$")
    at = next((i for i in range(begin, end) if head.match(lines[i].rstrip("\n"))), None)
    if at is None:
        return None
    stop = next((i for i in range(at + 1, end) if lines[i].startswith(indent + "- ")), end)
    field = " " * (len(indent) + 2)
    rendered = yaml.safe_dump({key: value}, allow_unicode=True).rstrip("\n")
    for i in range(at + 1, stop):
        if re.match(rf"^{field}{re.escape(key)}\s*:", lines[i]):
            lines[i] = field + rendered + "\n"
            return "".join(lines)
    lines.insert(at + 1, field + rendered + "\n")
    return "".join(lines)


def _replace_checked(p: Path, doc: dict[str, Any], text: Optional[str] = None) -> None:
    """Write *doc* to *p* only if it loads as bindings (temp file, checked, renamed); a
    temp file that does not load is removed, and *p* is left as it was. *text* is the
    file edited in place (``_append_binding``, ``_set_line``): it is written when it loads as
    exactly *doc*; otherwise, or without one, *doc* is written out whole, which loses the
    file's comments, and when there was a file that is said in the log."""
    from core.ddd_bindings import load_bindings
    tmp = p.with_name(BINDINGS + ".tmp")
    kept = text is not None and _loads_as(text, doc)
    if not kept and p.is_file():
        logger.warning("local_binding: %s could not be edited in place; it is written out whole and its "
                       "comments are gone (the file before is %s.bak)", p, BINDINGS)
    tmp.write_text(text if kept else yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    try:
        load_bindings(tmp)                   # what is written must load (raises ValueError)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(p)


def _loads_as(text: str, doc: dict[str, Any]) -> bool:
    try:
        return yaml.safe_load(text) == doc
    except yaml.YAMLError:
        return False


def set_worktree(project_dir: Path, repo: str, root: Path) -> None:
    """Point the existing binding *repo* at the checkout *root* (``bind --relocate``):
    the rest of the binding is kept, and the rest of the file too: only its ``worktree`` line
    changes. Same write as ``record``: backed up, checked by ``load_bindings`` before it
    replaces the file."""
    project_dir, root = Path(project_dir), Path(root).resolve()
    p = project_dir / BINDINGS
    doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    rows = doc.get("bindings") if isinstance(doc, dict) else None
    hit = [b for b in rows or [] if isinstance(b, dict) and b.get("repo") == repo]
    if len(hit) != 1:
        raise ValueError(f"{BINDINGS} has no single binding named {repo!r}")
    hit[0]["worktree"] = str(root)
    shutil.copy2(p, p.with_name(BINDINGS + ".bak"))
    _replace_checked(p, doc, _set_line(p.read_text(encoding="utf-8"), repo, "worktree", str(root)))
