"""s_browser-agent `read --max-depth N` limits what is printed, and nothing else.

The flag reached only the fallback reader; the default one (the accessibility tree,
aria-perceive.mjs) printed the whole page whatever N was.

Questions answered (the real CLI under node, with a stand-in `playwright` package that
returns a fixed accessibility tree):
- N levels are printed, in the tree and in the list of elements; without the flag, all;
- every element keeps its index and its place among same-named ones, so `click <idx>` after
  a shallow read acts on the element it names;
- a depth that is no positive number is refused.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "s_browser-agent"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs node")

TREE = """\
- banner:
  - list:
    - listitem:
      - button "Edit"
- main:
  - button "Edit"
  - link "Docs":
    - /url: /docs
- button "Save\""""

#: every element is found by role+name; a click reports which one of them it was
PLAYWRIGHT = """
const TREE = %s;
const count = (role, name) => TREE.split('\\n').filter((l) => l.trim().startsWith(`- ${role} "${name}"`)).length;
const locator = (role, name, i = 0) => ({
  first: () => locator(role, name, 0), nth: (n) => locator(role, name, n),
  count: async () => count(role, name),
  boundingBox: async () => ({ x: 0, y: 0, width: 1, height: 1 }),
  click: async () => { console.error(`CLICKED ${role} ${name} ${i}`); },
  waitFor: async () => {}, isVisible: async () => true, scrollIntoViewIfNeeded: async () => {},
});
const page = new Proxy({
  locator: () => ({ ariaSnapshot: async () => TREE }),
  getByRole: (role, o = {}) => locator(role, o.name),
  title: async () => 'T', url: () => 'http://t/', evaluate: async () => 0,
}, { get: (t, k) => (k in t ? t[k] : k === 'then' ? undefined : async () => {}) });
const context = { pages: () => [page], newPage: async () => page };
export const chromium = { connectOverCDP: async () => ({ contexts: () => [context], close: async () => {} }) };
"""


@pytest.fixture
def agent(tmp_path):
    for name in ("aria-perceive.mjs", "wait-engine.mjs", "package.json"):
        shutil.copy(SKILL / name, tmp_path / name)
    # its state files are shared by every session of the machine: this copy keeps its own
    source = (SKILL / "browser-agent.mjs").read_text(encoding="utf-8")
    assert "'/tmp/" in source
    (tmp_path / "browser-agent.mjs").write_text(source.replace("'/tmp/", f"'{tmp_path}/"), encoding="utf-8")
    package = tmp_path / "node_modules" / "playwright"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"name": "playwright", "type": "module", "main": "index.mjs"}')
    (package / "index.mjs").write_text(PLAYWRIGHT % json.dumps(TREE))
    (tmp_path / ".browser-agent-state.json").write_text('{"cdpUrl": "http://127.0.0.1:1"}')

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([NODE, str(tmp_path / "browser-agent.mjs"), *args],
                              capture_output=True, text=True, timeout=60)
    return run


def _read(agent, *args: str) -> "tuple[list[str], list[str]]":
    """(the tree's lines, the listed elements) of one read"""
    out = agent("read", *args)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "perception fallback" not in out.stderr, out.stderr
    tree, _, listed = json.loads(out.stdout)["dom"].partition("\n\n--- Interactive elements ---\n")
    return tree.split("\n"), [line.lstrip("*") for line in listed.split("\n") if line]


def test_the_depth_limits_what_is_printed(agent):
    everything = ['[1] button "Edit" (#1)', '[2] button "Edit" (#2)', '[3] link "Docs"', '[4] button "Save"']
    assert _read(agent) == (TREE.split("\n"), everything)
    assert _read(agent, "--max-depth", "2") == (
        ["- banner:", "  - list:", "- main:", '  - button "Edit"', '  - link "Docs":', '- button "Save"'],
        everything[1:])
    assert _read(agent, "--max-depth", "1") == (["- banner:", "- main:", '- button "Save"'], everything[3:])


def test_a_click_after_a_shallow_read_acts_on_the_element_named(agent):
    _read(agent, "--max-depth", "2")
    out = agent("click", "2")
    assert "CLICKED button Edit 1" in out.stderr, out.stdout + out.stderr


@pytest.mark.parametrize("depth", [["0"], ["deep"], []])
def test_a_depth_that_is_no_number_is_refused(agent, depth):
    out = agent("read", "--max-depth", *depth)
    assert out.returncode != 0 and "--max-depth N" in out.stdout + out.stderr
