"""Bots/<id>/bot.yaml (core/bots/definition.py) and the protected paths it adds.

Design docs/design/2026-11-27-bots.md §3, §7: the definition's schema and validation (an
older version's ``runtime`` key is ignored); a Bot's SOP is what later runs read, so an unattended
job may not write it.
"""
from __future__ import annotations

import textwrap

import pytest

from core import protected_paths as pp
from core.bots import record_hashes, runner
from core.bots.definition import list_bots, load_bot
from tests.bots_fixtures import BOT, make_workspace, ready_bot


def _write(ws, body: str, bot: str = BOT):
    (ws / "Bots" / bot).mkdir(parents=True, exist_ok=True)
    (ws / "Bots" / bot / "bot.yaml").write_text(textwrap.dedent(body), encoding="utf-8")


def test_a_valid_definition_loads_with_no_problems(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    d = load_bot(ws, BOT)
    assert d.problems == []
    assert d.name == "Inbox Bot" and d.keeps.startswith("nobody")
    assert d.inputs == ["inbox"] and d.wakes_on_input("inbox")
    assert d.timers == ["08:00"]
    assert d.measures == [] and d.headline == "" and d.report == "weekly"
    assert list_bots(ws) == [BOT]


def test_every_kind_of_problem_is_named(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    _write(ws, """\
        name: ""
        inputs: [inbox, email]
        triggers:
          - input: calendar
          - timer: "25:00"
          - every: 5m
        measures: [misrouted, "Bad Id"]
        report: hourly
        color: blue
        """)
    problems = " | ".join(load_bot(ws, BOT).problems)
    for expected in ("name is required", "keeps is required", "unknown input 'email'",
                     "trigger input 'calendar'", "timer '25:00'", "unknown trigger 'every'",
                     "'Bad Id' is not a measure id", "report is one of", "unknown key color"):
        assert expected in problems, expected


def test_the_report_is_weekly_or_none_and_an_older_daily_is_the_weekly_it_always_was(tmp_path, monkeypatch):
    """There is one report, the week's (design 2026-12-01-bot-weekly-report §4). A definition
    that says ``daily`` got the weekly one: it keeps working and says so."""
    from core.bots.definition import REPORTS
    assert REPORTS == ("weekly", "none")
    ws = make_workspace(tmp_path, monkeypatch)
    path = ws / "Bots" / BOT / "bot.yaml"
    text = "\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.startswith("report:"))
    for said, means in (("daily", "weekly"), ("weekly", "weekly"), ("none", "none")):
        path.write_text(f"{text}\nreport: {said}\n", encoding="utf-8")
        d = load_bot(ws, BOT)
        assert (d.problems, d.report) == ([], means), said


def test_measures_name_what_the_product_computes_and_an_old_script_is_ignored(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    path = ws / "Bots" / BOT / "bot.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "measures: [my_script, misrouted, misrouted]\nheadline: my_script\n", encoding="utf-8")
    d = load_bot(ws, BOT)
    assert d.problems == [] and d.measures == ["misrouted"] and d.headline == ""
    path.write_text(text + "headline: sent_unedited_share\n", encoding="utf-8")
    assert load_bot(ws, BOT).headline == "sent_unedited_share"


def test_a_folder_name_that_is_not_an_id_and_an_unreadable_file(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    assert load_bot(ws, "Not An Id").problems
    _write(ws, "name: [unclosed\n")
    assert "cannot be read" in load_bot(ws, BOT).problems[0]
    _write(ws, "- a list\n")
    assert "not a mapping" in load_bot(ws, BOT).problems[0]


@pytest.mark.parametrize("runtime", [
    "{home: local}", "{home: elastic}", "{home: 'hive:h1', always_on: true}",
    "{home: 'cloud-desktop:office', needs_private: the wiki, delegate: {research: [elastic]}}",
    "{home: mars, where: x}", "local", ""])
def test_an_older_runtime_key_loads_whatever_it_holds_and_the_file_stays(tmp_path, monkeypatch, runtime):
    """A bot.yaml written when a Bot could run elsewhere names its home: it loads with no
    problem, runs here, and its bytes (a protected record) are never rewritten."""
    ws = make_workspace(tmp_path, monkeypatch)
    path = ws / "Bots" / BOT / "bot.yaml"
    without = load_bot(ws, BOT)
    path.write_text(path.read_text(encoding="utf-8") + f"runtime: {runtime}\n", encoding="utf-8")
    before = path.read_bytes()
    assert load_bot(ws, BOT) == without and without.problems == []
    ready_bot(ws)
    assert record_hashes.changed(BOT) == [] and path.read_bytes() == before
    assert runner.bot_status(ws, BOT).state == runner.ONLINE


def test_runs_later_rules_cover_every_bots_sop(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    rules = pp.runs_later_rules()
    base = pp.rule_path(ws / "Bots")
    assert base + "/*/SOP.md" in rules
    # an unattended job gets them as Edit deny rules (jobs.executor._job_settings)
    assert f"Edit({base}/*/SOP.md)" in pp.deny_rules(edit=rules)


def test_credential_paths_are_the_credential_rules_as_paths(tmp_path, monkeypatch):
    make_workspace(tmp_path, monkeypatch)
    paths = {str(p) for p in pp.credential_paths()}
    for rule in pp.credential_rules():
        text = rule[:-3] if rule.endswith("/**") else rule
        expected = str(pp.Path.home() / text[2:]) if text.startswith("~/") else text[1:]
        assert expected in paths
