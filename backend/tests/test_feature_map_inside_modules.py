"""The part of a replay that runs in a namespace starts with the modules it is given.

A namespace holds only ``replay_ns.MODULES`` of the backend. A new import in one of them broke
every replay on every Hive while all tests passed: the tests that make a namespace need
bubblewrap and are not in CI. This one makes no namespace, so it runs anywhere: a folder with
those modules and nothing else of the backend, and a Python that sees only that folder.
"""
from __future__ import annotations

import ast
import subprocess
import sys

from core.feature_map import replay_inside, replay_ns


def _imported_inside() -> list[str]:
    """Every ``core`` module replay_inside imports, wherever in it the import stands."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(open(replay_inside.__file__, encoding="utf-8").read())):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("core"):
            package = node.module == "core.feature_map"
            out |= {f"{node.module}.{a.name}" for a in node.names} if package else {node.module}
    return sorted(out)


def test_the_inside_part_finds_every_module_it_imports(tmp_path):
    for m in replay_ns.MODULES:
        (tmp_path / m).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / m).symlink_to(replay_ns.BACKEND / m)
    names = _imported_inside()
    assert {"core.feature_map.files", "core.feature_map.replay", "core.feature_map.sandbox"} <= set(names)
    code = (f"import importlib, sys; sys.path.insert(0, {str(tmp_path)!r}); "
            f"[importlib.import_module(n) for n in {names!r}]")
    got = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr[-800:]
