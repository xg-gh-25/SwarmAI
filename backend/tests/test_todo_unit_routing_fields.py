"""A todo unit says why its work was left and how much it matters (design
docs/design/2026-12-24-todo-admission-and-close-judge.md §6, §7): contracts_v2 refuses one
without ``left_because`` or ``priority``, and the extraction prompts no longer say that the
session summary writes ToDos."""
from __future__ import annotations

import pytest

from tests.test_cdf_todo_contract import todo


def test_todo_unit_needs_left_because_and_priority():
    from core.ingestion import contracts_v2 as c
    assert c.SOURCE_UNIT.validate_python(todo()).left_because == "needs_person"
    for missing in ("left_because", "priority", "priority_reason", "acceptance"):
        unit = todo()
        unit.pop(missing)
        with pytest.raises(ValueError):
            c.SOURCE_UNIT.validate_python(unit)
    for bad in ({"left_because": "forgot"}, {"priority": "none"}, {"person_reason": None},
                {"left_because": "waits_on", "person_reason": None},
                {"left_because": "waits_on", "person_reason": None, "start_when": "soon"},
                {"left_because": "scope", "person_reason": None, "start_when": '{"kind": "date"}'}):
        with pytest.raises(ValueError):
            c.SOURCE_UNIT.validate_python(todo(**bad))
    waits = c.SOURCE_UNIT.validate_python(todo(left_because="waits_on", person_reason=None,
                                               start_when='{"kind": "date", "at": "2999-01-01"}'))
    assert waits.start_when
    assert any("left_because" in rule for rule in c.UNIT_RULES["todo"])


def test_the_stale_session_summary_sentence_is_gone():
    """The session summary has written no ToDo since 2026-11-01: no prompt says it does."""
    import inspect
    from core.ingestion import contracts_v2
    from core.ingestion.sources import s7_review
    text = inspect.getsource(contracts_v2)
    assert "written by the session's own activity summary" not in text
    assert "ToDo" in contracts_v2.EVENT_RULE and "todo unit" in contracts_v2.EVENT_RULE
    assert "left_because" in s7_review._left_work(("todo",))
