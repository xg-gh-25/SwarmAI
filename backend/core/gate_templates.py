"""Brain gate templates this product ships (``backend/templates/gate-templates/``).

A template is a neutral Brain gate any Brain may use: ``<name>.py`` (the gate,
``core.project_agent_session.run_gates`` protocol) and, beside it, ``test_<name>.py``
(its own tests). A Brain enables one by having it in its ``3-gates/`` and naming it in
its Project Agent definition's ``gates.enforce``; the gate runs from the Brain's copy, so
it travels to a Hive with the Brain and its digest is pinned like any other gate.

    python -m core.gate_templates list
    python -m core.gate_templates add <Brain name or directory> <gate>

``add`` copies the gate and its test into the Brain's ``3-gates/``, each only if absent
(a Brain's own edit is never overwritten, and a link there is never written through), and
says what it copied; enforcing it stays
the definition's ``gates.enforce``. An internal Brain gets the gates its toolkit's
manifest lists from here when the toolkit does not carry its own copy
(``core.internal_toolkit.gate_source``); for those, ``core.internal_provisioning`` also
refreshes a copy left unmodified when its source changes (``install`` itself never does).

Public: ``templates_dir()``, ``names()``, ``template(name)``, ``install(project_dir, name,
source=None)``.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")


def templates_dir() -> Path:
    from utils.backend_bin import bundled_path
    return bundled_path("templates", "gate-templates")


def names() -> list[str]:
    """The shipped templates' gate names."""
    root = templates_dir()
    if not root.is_dir():
        return []
    return sorted(p.stem for p in root.glob("*.py")
                  if p.is_file() and not p.name.startswith("test_") and _NAME.match(p.stem))


def template(name: str) -> Optional[Path]:
    """The shipped template of gate *name*, or None."""
    if not _NAME.match(name or "") or name.startswith("test_"):
        return None
    p = templates_dir() / f"{name}.py"
    return p if p.is_file() else None


def install(project_dir: Path, name: str, source: Optional[Path] = None) -> list[str]:
    """Copy gate *name* (from *source*, default the shipped template) and its
    ``test_<name>.py`` when one is beside it into *project_dir*'s ``3-gates/``, each only
    if absent. Returns the files copied, relative to the Brain. Raises ``ValueError`` for a
    gate there is no source of."""
    from core.ddd_paths import ddd_write_path
    src = source if source is not None else template(name)
    if src is None or not src.is_file():
        raise ValueError(f"no gate template named {name!r} (shipped: {', '.join(names()) or 'none'})")
    project_dir = Path(project_dir).absolute()
    gates_root = ddd_write_path(project_dir, "gates")
    if gates_root.is_symlink() or not gates_root.resolve().is_relative_to(project_dir.resolve()):
        raise ValueError(f"{gates_root} is not a directory of the Brain; nothing copied")
    copied: list[str] = []
    for s in (src, src.with_name(f"test_{name}.py")):
        dst = gates_root / f"{name}.py" if s == src else gates_root / s.name
        # a link is never written through (lexists: a dangling link counts as there)
        if s.is_file() and not s.is_symlink() and not os.path.lexists(dst):
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(s.read_bytes())
            copied.append(f"3-gates/{dst.name}")
    return copied


def _brain_dir(arg: str) -> Path:
    p = Path(arg).expanduser()
    if p.is_dir():
        return p
    from config import get_swarmws
    p = Path(get_swarmws()) / "Projects" / arg
    if not p.is_dir():
        raise ValueError(f"no Brain named {arg!r}")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m core.gate_templates",
                                 description="The Brain gate templates SwarmAI ships.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the shipped gate templates")
    a = sub.add_parser("add", help="copy a gate template into a Brain's 3-gates/")
    a.add_argument("brain", help="the Brain's name or directory")
    a.add_argument("gate")
    args = ap.parse_args(argv)
    if args.cmd == "list":
        print(json.dumps({"templates": names()}))
        return 0
    try:
        copied = install(_brain_dir(args.brain), args.gate)
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps({"copied": copied,
                      "enforce": f"name {args.gate!r} in the Project Agent definition's gates.enforce"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
