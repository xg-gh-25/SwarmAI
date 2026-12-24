"""A todo unit says how much it matters (design
docs/design/2026-12-24-todo-admission-and-close-judge.md §7): contracts_v2 refuses one
without ``priority``. Why it was left (``left_because``) may still be carried but routes
nothing since no ToDo is made from a todo unit (the person's rule, 2026-12-24), so it is
optional and no rule or prompt asks for it; the extraction prompts no longer say that the
session summary writes ToDos."""
from __future__ import annotations

import pytest

from tests.test_cdf_todo_contract import todo


def test_todo_unit_needs_priority_and_left_because_is_optional():
    from core.ingestion import contracts_v2 as c
    assert c.SOURCE_UNIT.validate_python(todo()).left_because == "needs_person"
    for missing in ("priority", "priority_reason", "acceptance"):
        unit = todo()
        unit.pop(missing)
        with pytest.raises(ValueError):
            c.SOURCE_UNIT.validate_python(unit)
    for bad in ({"left_because": "forgot"}, {"priority": "none"}):
        with pytest.raises(ValueError):
            c.SOURCE_UNIT.validate_python(todo(**bad))
    bare = todo()
    for key in ("left_because", "person_reason"):
        bare.pop(key)
    assert c.SOURCE_UNIT.validate_python(bare).left_because is None
    assert c.SOURCE_UNIT.validate_python(todo(left_because="waits_on", person_reason=None)).start_when is None
    assert not any("left_because" in rule for rule in c.UNIT_RULES["todo"])


def test_the_stale_session_summary_sentence_is_gone():
    """The session summary has written no ToDo since 2026-11-01: no prompt says it does."""
    import inspect
    from core.ingestion import contracts_v2
    from core.ingestion.sources import s7_review
    text = inspect.getsource(contracts_v2)
    assert "written by the session's own activity summary" not in text
    assert "ToDo" in contracts_v2.EVENT_RULE and "todo unit" in contracts_v2.EVENT_RULE
    assert "left_because" not in s7_review._left_work(("todo",))
