"""Corrections and repeats per 100 of the person's messages (core/ingestion/message_rate.py;
design docs/design/2026-10-31-cognition-level.md § 4.1). Temporary stores, a stub judge that
labels by the message's own words."""
from __future__ import annotations

import json
import re

import pytest

from core.ingestion import cognition_level as cl
from core.ingestion import health
from core.ingestion import message_rate as mr
from tests.test_cognition_level import NOW, env, say  # noqa: F401 -- env is a fixture

WAKE = "[Swarm Out auto-continue] wrong wrong again: runs you dispatched need you"


class Labels:
    """Labels "wrong" as a correction and "again" as said before; keeps what it was sent."""

    def __init__(self, drop: int | None = None, fail: bool = False):
        self.drop, self.fail, self.prompts = drop, fail, []

    def __call__(self, prompt, **kw):
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("down")
        rows = [{"n": int(n), "corrects": "wrong" in text, "repeat": "again" in text}
                for n, text in re.findall(r'<message n="(\d+)">(.*?)</message>', prompt)]
        return {"labels": rows[:self.drop]}


def run(env, judge):
    with health.connect_health() as conn:
        out = mr.judge_messages(conn, env["data"], call=judge, model_id="m", now=NOW)
        return out, mr.counts(conn)


def test_a_long_session_is_labelled_in_chunks_with_the_earlier_messages_as_context(env):
    texts = [f"m{i}" for i in range(mr.CHUNK + 5)]
    texts[3], texts[mr.CHUNK + 1] = "that is wrong", "wrong again"
    texts[7] = "again, please continue"                    # said again, corrects nothing
    for i, text in enumerate(texts):
        say(env["data"], "s1", 1, text, n=i)
    judge = Labels()
    out, counts = run(env, judge)
    assert out == {"judged": 1, "failed": 0} and len(judge.prompts) == 2
    assert list(counts.values()) == [(len(texts), 2, 1)]
    assert "<earlier>" not in judge.prompts[0]
    assert '"that is wrong"' in judge.prompts[1].split("</earlier>")[0]
    # the positions are the messages' own in the session-week, not the chunk's
    with health.connect_health() as conn:
        assert [json.loads(x) for x in conn.execute("SELECT corrects, repeats FROM message_marks").fetchone()] \
            == [[4, mr.CHUNK + 2], [mr.CHUNK + 2]]


def test_only_the_persons_messages_are_labelled_and_counted(env):
    say(env["data"], "s1", 1, "that is wrong", n=0)
    say(env["data"], "s1", 1, WAKE, n=1)
    say(env["data"], "bot", 1, WAKE, n=0)
    judge = Labels()
    _, counts = run(env, judge)
    assert counts == {("s1", cl.week_label(cl.weeks(NOW)[-2][1])): (1, 1, 0)}
    assert not any("auto-continue" in p for p in judge.prompts)


def test_labelled_once_and_again_only_when_the_messages_change(env):
    say(env["data"], "s1", 0, "hello")
    assert run(env, Labels())[0]["judged"] == 1
    judge = Labels()
    assert run(env, judge)[0]["judged"] == 0 and judge.prompts == []
    say(env["data"], "s1", 0, "wrong", n=1)
    out, counts = run(env, Labels())
    assert out["judged"] == 1 and list(counts.values()) == [(2, 1, 0)]


@pytest.mark.parametrize("judge", [lambda: Labels(fail=True), lambda: Labels(drop=1)],
                         ids=["the call fails", "an answer that leaves messages out"])
def test_no_count_from_a_failed_or_partial_answer_and_it_is_given_up_after_three(env, judge):
    for n in range(3):
        say(env["data"], "s1", 0, "wrong", n=n)
    for _ in range(cl.MAX_ATTEMPTS):
        assert run(env, judge()) == ({"judged": 0, "failed": 1}, {})
    assert run(env, Labels()) == ({"judged": 0, "failed": 0}, {})      # given up on this text
    say(env["data"], "s1", 0, "wrong", n=3)
    assert run(env, Labels())[0]["judged"] == 1                        # other text: asked again


def _weeks(before: list[mr.Count], now: list[mr.Count]) -> list[dict[str, mr.Count]]:
    """Eight weeks; every week's sessions are new ones."""
    return [{f"{i}-{n}": c for n, c in enumerate(before if i < cl.TREND_WEEKS else now)}
            for i in range(2 * cl.TREND_WEEKS)]


def test_the_rates_are_per_message_and_called_only_outside_their_interval():
    steady = [(10, 2, 0), (20, 6, 1), (30, 9, 1)]
    r = mr.rates(_weeks(steady, steady))
    assert (r["messages"], r["before_messages"]) == (240, 240)
    assert r["corrections"]["now"] == r["corrections"]["before"] == 28.3 and r["repeats"]["now"] == 3.3
    assert r["corrections"]["direction"] == "same" and r["corrections"]["margin"] > 0
    more = [(10, 5, 2), (20, 11, 4), (30, 16, 6)]
    r = mr.rates(_weeks(steady, more))
    assert r["corrections"]["direction"] == r["repeats"]["direction"] == "worse" and r["repeats"]["low"] > 0
    assert mr.rates(_weeks(more, steady))["repeats"]["direction"] == "better"


def test_the_interval_counts_sessions_not_messages():
    """The same totals: spread evenly over the sessions, the rise shows; all of it in one
    long session, it is that session's and no change of Swarm's."""
    base = [(40, 8, 0)] * 3
    even = mr.rates(_weeks(base, [(40, 14, 0)] * 3))["corrections"]
    weeks = _weeks(base, base)
    weeks[-1] = {"a": (1, 0, 0), "b": (1, 0, 0), "c": (118, 96, 0)}
    one = mr.rates(weeks)["corrections"]
    assert even["now"] == one["now"] == 35.0
    assert even["direction"] == "worse" and one["direction"] == "same"


def test_a_session_of_several_weeks_is_one_session():
    """Twelve sessions, six of them in all four weeks of a window: counted once each."""
    def window(rise: int) -> list[dict[str, mr.Count]]:
        return [{f"{rise}-{n}": (40, 4 + 3 * (n % 6) + rise, 0) for n in range(12)}] * cl.TREND_WEEKS
    r = mr.rates(window(0) + window(3))["corrections"]
    assert r["difference"] == 7.5 and r["direction"] == "same"
    few = [{f"s{n}": (40, 9, 0) for n in range(3)}] * (2 * cl.TREND_WEEKS)
    assert mr.rates(few)["corrections"]["now"] is None         # three sessions, not twelve


def test_no_repeat_at_all_still_has_a_width():
    none = [(10, 2, 0)] * 3
    weeks = _weeks(none, none)
    weeks[-1] = {f"n{i}": (10, 2, 1) for i in range(3)}
    weeks[-2] = {**weeks[-2], "n9": (10, 2, 1)}
    del weeks[-2][next(iter(weeks[-2]))]                         # 4 of 120, after 0 of 120
    assert mr.rates(weeks)["repeats"]["direction"] == "same"
    assert mr.rates(_weeks(none, [(10, 2, 1)] * 3))["repeats"]["direction"] == "worse"


def test_the_context_keeps_whole_newest_messages_within_its_room():
    big = "x" * (mr.CONTEXT_CHARS // 2)
    assert mr._context(["old", big, big]) == [big, big]
    assert mr._context(["old", big, "new"]) == ["old", big, "new"]


def test_too_few_labelled_sessions_give_no_rate():
    r = mr.rates(_weeks([(10, 5, 1)] * 3, [(10, 5, 1)] * 2))
    assert r["corrections"]["now"] is None and r["corrections"]["direction"] is None
    assert mr.rates([{"s": (10, 5, 1)}] * 7) is None


def test_the_stored_messages_to_the_headline_and_the_route_model(env, monkeypatch):
    from core import north_star
    from routers.cognition_health import CognitionLevel
    monkeypatch.setattr(cl, "_corrections", lambda now: ([], None))
    for back in range(8):
        for i in range(3):
            for n in range(5):
                say(env["data"], f"w{back}-{i}", back, "wrong again" if back < 4 and n < 2 else "next", n=n)
    run(env, Labels())
    env["data"].execute("DELETE FROM messages WHERE session_id='w0-0'")     # deleted by the person
    level = cl.level(NOW, workspace=env["ws"])
    assert level["messages"]["messages"] == 55 and level["messages"]["repeats"]["now"] == 40.0
    line, detail, measures = north_star._cognition({**level, "weeks": [
        {"week": "W44", "sessions": 9, "not_corrected_rate": 0.5}]})
    assert ("; of every 100 of your messages 40.0 corrected me (0.0 before: worse), "
            "40.0 had to say it again (0.0 before: worse)") in line
    assert any("55 vs 60 messages" in d for d in detail) and measures["messages"] == level["messages"]
    CognitionLevel.model_validate(level)
    assert "by" not in level["weeks"][0]


def test_the_health_pass_labels_the_messages(env, monkeypatch):
    seen = []
    monkeypatch.setattr(mr, "judge_messages", lambda conn, data, **kw: seen.append(sorted(kw)))
    monkeypatch.setattr("core.north_star.refresh", lambda: {})
    monkeypatch.setattr(health, "run_checks", lambda *a: [])
    say(env["data"], "s1", 0, "hello")
    assert health.run(workspace=env["ws"], call=Labels(fail=True), model_id="m", now=NOW)["status"] == "success"
    assert seen == [["call", "model_id", "now", "renew"]]
