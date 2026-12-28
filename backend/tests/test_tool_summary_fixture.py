"""Binds the frontend tool-call adapter to the backend summary SSOT.

The desktop chat turns each tool_use's ``summary`` string (produced by
``core.tool_summarizer.summarize_tool_use``) into the text and the file path of its row
(``desktop/src/pages/chat/turnView.ts::toolCall``). That adapter parses the
summary by prefix, so the two sides are one contract living in two languages.

This test keeps them bound: a committed fixture
(``desktop/src/pages/chat/__fixtures__/tool-summaries.json``) holds the EXACT
summaries the backend produces for one representative input per tool category,
and the frontend contract test (``turnView.contract.test.ts``) asserts every one
of them loses the summarizer's own words and gives a file tool's path. If the backend wording changes, THIS test goes
red until the fixture is regenerated — and then the frontend test proves (or
refutes) that the adapter still understands the new wording.

Regenerate after an intentional backend change:
    SWARMAI_REGEN_TOOL_SUMMARY_FIXTURE=1 pytest tests/test_tool_summary_fixture.py
"""

import json
import os
from pathlib import Path

from core.tool_summarizer import get_tool_category, summarize_tool_use

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "desktop" / "src" / "pages" / "chat" / "__fixtures__" / "tool-summaries.json"
)

# (tool name, input). One per backend category,
# plus the shapes the adapter special-cases (cd-prefixed Bash, grep, cat, MCP).
CASES = [
    ("Bash", {"command": "cd /Users/x/repo && grep -n \"needle\" src/a.ts"}),
    ("Bash", {"command": "cat desktop/src/pages/chat/turnView.ts | head -40"}),
    ("Bash", {"command": "ls -la desktop/src"}),
    ("Bash", {"command": "git log --oneline -5"}),
    ("Read", {"file_path": "/Users/x/repo/backend/core/tool_summarizer.py"}),
    ("Write", {"file_path": "/Users/x/repo/desktop/src/a.ts"}),
    ("Edit", {"file_path": "/Users/x/repo/desktop/src/b.ts"}),
    ("Grep", {"pattern": "useState"}),
    ("Glob", {"pattern": "**/*.tsx"}),
    ("WebFetch", {"url": "https://example.com/docs/page"}),
    ("WebSearch", {"query": "claude opus release notes"}),
    ("ToolSearch", {"query": "select:Bash,Read"}),
    ("Skill", {"skill": "s_pdf"}),
    ("LS", {"path": "/Users/x/repo/desktop"}),
    ("TodoWrite", {"todos": [{"content": "a"}, {"content": "b"}]}),
    ("Agent", {"task_description": "inventory streaming surfaces"}),
    ("Task", {"prompt": "review the diff for correctness", "name": "reviewer"}),
    ("mcp__coe__search_coe", {"query": "lambda timeout"}),
    ("SomethingNew", {"name": "x"}),
    # Branch coverage the adapter depends on (Gate-2 API-contract review):
    ("Bash", {}),                                                    # "Using Bash" fallback
    ("TodoWrite", {"todos": [{"content": "a"}], "file_path": "/x/tasks.md"}),
    ("Agent", {"name": "reviewer"}),                                # name-only
    ("mcp__coe__search_coe", {}),                                    # MCP, no context
    ("mcp__fs__read_file", {"path": "/x/a.md"}),                     # MCP whose last token is a category
    ("Read", {"file_path": "/x/" + "d" * 220 + "/file.ts"}),         # truncated at 200 chars
]


def _build() -> list[dict]:
    return [
        {
            "name": name,
            "category": get_tool_category(name),
            "summary": summarize_tool_use(name, data),
        }
        for name, data in CASES
    ]


def test_fixture_matches_backend_summaries():
    current = _build()
    if os.environ.get("SWARMAI_REGEN_TOOL_SUMMARY_FIXTURE") == "1":
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert FIXTURE.exists(), f"missing fixture {FIXTURE} — regenerate (see module docstring)"
    committed = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert committed == current, (
        "backend tool summaries changed — regenerate the fixture and re-run the "
        "frontend turnView.contract test (see module docstring)"
    )


def test_every_backend_category_is_covered():
    # Derived from the summarizer's OWN category table, so a category added there
    # without a fixture case turns this red instead of silently skipping the contract.
    from core.tool_summarizer import _CATEGORY_SETS

    expected = {category for category, _ in _CATEGORY_SETS} | {"agent", "fallback"}
    covered = {get_tool_category(name) for name, _ in CASES}
    assert expected <= covered, sorted(expected - covered)
