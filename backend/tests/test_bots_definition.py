"""Bots/<id>/bot.yaml (core/bots/definition.py) and the protected paths it adds.

Design docs/design/2026-11-27-bots.md §3, §7: the definition's schema and validation (the
runtime keys too: whether a place can run the Bot is core/bots/runtime's, tested in
test_bots_runtime); a Bot's SOP and scripts are what later runs read, so an unattended
job may not write them.
"""
from __future__ import annotations

import textwrap

from core import protected_paths as pp
from core.bots.definition import list_bots, load_bot
from tests.bots_fixtures import BOT, make_workspace


def _write(ws, body: str, bot: str = BOT):
    (ws / "Bots" / bot).mkdir(parents=True, exist_ok=True)
    (ws / "Bots" / bot / "bot.yaml").write_text(textwrap.dedent(body), encoding="utf-8")


def test_a_valid_definition_loads_with_no_problems(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch, measures=("handled_share",))
    d = load_bot(ws, BOT)
    assert d.problems == []
    assert d.name == "Inbox Bot" and d.keeps.startswith("nobody")
    assert d.inputs == ["inbox"] and d.wakes_on_input("inbox")
    assert d.timers == ["08:00"]
    assert d.runtime_home == "local" and d.measures == ["handled_share"] and d.report == "weekly"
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
        runtime: {home: mars}
        measures: [missing_script, "Bad Id"]
        report: hourly
        color: blue
        """)
    problems = " | ".join(load_bot(ws, BOT).problems)
    for expected in ("name is required", "keeps is required", "unknown input 'email'",
                     "trigger input 'calendar'", "timer '25:00'", "unknown trigger 'every'",
                     "unknown runtime.home 'mars'", "measure missing_script has no script",
                     "'Bad Id' is not a script id", "report is one of", "unknown key color"):
        assert expected in problems, expected


def test_a_folder_name_that_is_not_an_id_and_an_unreadable_file(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    assert load_bot(ws, "Not An Id").problems
    _write(ws, "name: [unclosed\n")
    assert "cannot be read" in load_bot(ws, BOT).problems[0]
    _write(ws, "- a list\n")
    assert "not a mapping" in load_bot(ws, BOT).problems[0]


def test_every_runtime_place_and_its_keys_load(tmp_path, monkeypatch):
    for home in ("local", "elastic", "cloud-desktop:office", "hive:h1", "auto"):
        ws = make_workspace(tmp_path / home.replace(":", "-"), monkeypatch, runtime=home)
        d = load_bot(ws, BOT)
        assert d.problems == [] and d.runtime_home == home
        assert d.runtime_always_on is False and d.runtime_needs_private == "" and d.delegate == {}
    ws = make_workspace(tmp_path / "more", monkeypatch, runtime_more=(
        "  always_on: true\n  needs_private: reads the internal wiki\n"
        "  delegate:\n    research: [elastic, cloud-desktop:office, elastic]\n"))
    d = load_bot(ws, BOT)
    assert d.problems == []
    assert d.runtime_always_on is True and d.runtime_needs_private == "reads the internal wiki"
    assert d.delegate == {"research": ["elastic", "cloud-desktop:office"]}


def test_runtime_keys_that_are_wrong_are_named(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch, runtime='"cloud-desktop:"', runtime_more=(
        "  always_on: yes please\n  where: mars\n"
        "  delegate:\n    research: [local]\n    drafting: [elastic]\n"))
    problems = " | ".join(load_bot(ws, BOT).problems)
    for expected in ("unknown runtime.home 'cloud-desktop:'", "runtime.always_on is true or false",
                     "unknown key runtime.where", "runtime.delegate.research: unknown place 'local'",
                     "runtime.delegate: unknown step 'drafting'"):
        assert expected in problems, expected


def test_runs_later_rules_cover_every_bots_sop_and_scripts(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    rules = pp.runs_later_rules()
    base = pp.rule_path(ws / "Bots")
    assert base + "/*/SOP.md" in rules
    assert base + "/*/scripts/**" in rules
    # an unattended job gets them as Edit deny rules (jobs.executor._job_settings)
    assert f"Edit({base}/*/SOP.md)" in pp.deny_rules(edit=rules)


def test_credential_paths_are_the_credential_rules_as_paths(tmp_path, monkeypatch):
    make_workspace(tmp_path, monkeypatch)
    paths = {str(p) for p in pp.credential_paths()}
    for rule in pp.credential_rules():
        text = rule[:-3] if rule.endswith("/**") else rule
        expected = str(pp.Path.home() / text[2:]) if text.startswith("~/") else text[1:]
        assert expected in paths
