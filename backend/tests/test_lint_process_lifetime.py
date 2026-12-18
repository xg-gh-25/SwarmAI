"""scripts/lint_process_lifetime: every spawn in backend non-test code goes through
core.process_group or says on its call line why its lifetime is bounded.

Both ways: an unannotated spawn fails with file:line (however subprocess/asyncio/os was
imported, and a spawn function passed as a value), an annotated one and a process_group one
pass, ``subprocess.run`` in a string or a comment is ignored, a ``Popen`` used as a type is not
a spawn; the scope leaves tests out, and the whole tree is clean.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "scripts"))
import lint_process_lifetime as lpl  # noqa: E402


def _f(src: str) -> list[str]:
    return lpl.lint_source(src, "backend/x.py")


def test_unannotated_spawns_fail_with_file_and_line():
    out = _f("import subprocess\n\nsubprocess.Popen(['make'])\n")
    assert out and out[0].startswith("backend/x.py:3:") and "subprocess.Popen" in out[0]
    for src in ("import subprocess\nsubprocess.run(cmd, shell=True)\n",
                "import subprocess as sp\nsp.check_output(['x'])\n",
                "from subprocess import run as r\nr(['x'])\n",
                "import asyncio\nasync def f():\n    await asyncio.create_subprocess_exec('x')\n",
                "from asyncio import create_subprocess_shell\ncreate_subprocess_shell('x')\n",
                "import asyncio\nasyncio.subprocess.create_subprocess_exec('x')\n",
                "import os\nos.system('make')\n",
                "import asyncio, subprocess\nasyncio.to_thread(subprocess.run, ['x'])\n",
                "def f():\n    import subprocess\n    subprocess.call(['x'])\n"):
        assert _f(src), src


def test_annotated_and_process_group_spawns_pass():
    for src in (
        "import subprocess\nsubprocess.run(['git', 'rev-parse'])  # lifetime: short one-shot\n",
        "import subprocess\nsubprocess.run(  # lifetime: short one-shot, no children\n"
        "    ['git', 'rev-parse'],\n    timeout=5)\n",
        "import subprocess\nfrom core.process_group import NEW_GROUP\n"
        "subprocess.Popen(['make'], **NEW_GROUP)\n",
        "import subprocess\nfrom core import process_group\n"
        "subprocess.Popen(['make'], **process_group.NEW_GROUP)\n",
        "from core import process_group\nprocess_group.run(['make'], timeout=5)\n",
    ):
        assert _f(src) == [], src


def test_text_in_strings_and_comments_is_not_a_spawn():
    for src in ('x = "subprocess.run([\'make\'])"\n',
                "# subprocess.Popen(['make'])\n",
                '"""Use subprocess.run(cmd) here."""\n',
                "import subprocess\ndef f(p: subprocess.Popen) -> subprocess.Popen:\n"
                "    return isinstance(p, subprocess.Popen)\n",
                "run(['x'])\n",                        # a local function, not subprocess's
                "import mylib\nmylib.run(['x'])\n"):
        assert _f(src) == [], src


def test_popen_as_a_value_a_base_class_and_loop_spawns_are_spawns():
    """Popen counts as a type only in an annotation or as isinstance's class: passed to a
    thread or a partial, or derived from, it starts processes."""
    for src in ("import subprocess, asyncio\nasyncio.to_thread(subprocess.Popen, ['x'])\n",
                "import subprocess, functools\nfunctools.partial(subprocess.Popen, ['x'])\n",
                "import subprocess\nclass P(subprocess.Popen):\n    pass\n",
                "import asyncio\nasync def f(loop):\n    await loop.subprocess_exec(P, 'x')\n",
                "async def f(loop):\n    await loop.subprocess_shell(P, 'x')\n",
                "import os.path\nos.system('x')\n",
                "from subprocess import *\nrun(['x'])\n"):
        assert _f(src), src


def test_new_group_counts_only_from_process_group():
    for src in ("import subprocess\nNEW_GROUP = {}\nsubprocess.Popen(['x'], **NEW_GROUP)\n",
                "import subprocess, other\nsubprocess.Popen(['x'], **other.NEW_GROUP)\n"):
        assert _f(src), src
    for src in ("import subprocess\nimport core.process_group\n"
                "subprocess.Popen(['x'], **core.process_group.NEW_GROUP)\n",
                "import subprocess\nimport core.process_group as pg\n"
                "subprocess.Popen(['x'], **pg.NEW_GROUP)\n",
                "import subprocess\nfrom core.process_group import NEW_GROUP as G\n"
                "subprocess.Popen(['x'], **G)\n",
                "from core import process_group\nasync def f(loop):\n"
                "    await loop.subprocess_exec(P, 'x', **process_group.NEW_GROUP)\n"):
        assert _f(src) == [], src
    for src in ("from . import process_group\nimport subprocess\n"
                "subprocess.Popen(['x'], **process_group.NEW_GROUP)\n",
                "from .process_group import NEW_GROUP\nimport subprocess\n"
                "subprocess.Popen(['x'], **NEW_GROUP)\n"):
        assert lpl.lint_source(src, "backend/core/x.py") == [], src       # relative, in core/
        assert lpl.lint_source(src, "backend/hive/x.py"), src             # another package's
    own = "import subprocess\nNEW_GROUP = {}\nsubprocess.Popen(['x'], **NEW_GROUP)\n"
    assert lpl.lint_source(own, "backend/core/process_group.py") == []


def test_an_empty_note_does_not_count():
    assert _f("import subprocess\nsubprocess.run(['x'])  # lifetime:\n")


def test_note_must_be_on_the_call_line():
    assert _f("import subprocess\n# lifetime: short\nsubprocess.run(['x'])\n")


def test_scope_leaves_tests_out():
    for rel in ("backend/tests/a.py", "backend/skills/s/tests/b.py", "backend/scripts/x_test.py",
                "backend/core/test_y.py", "backend/conftest.py"):
        assert lpl._is_test_path(rel), rel
    for rel in ("backend/core/a.py", "backend/scripts/testdata_gen.py"):
        assert not lpl._is_test_path(rel), rel


def test_unparsable_file_is_reported():
    assert "does not parse" in lpl.lint_source("def x(:\n", "bad.py")[0]


def test_whole_tree_is_clean():
    r = subprocess.run(  # lifetime: the lint itself, a short one-shot
        [sys.executable, str(BACKEND / "scripts" / "lint_process_lifetime.py")],
        capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-4000:]
    assert "all accounted for" in r.stdout
