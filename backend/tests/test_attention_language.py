"""Needs You item text follows the app's language (core/ui_language), and nothing else does.

Every collector branch (tests/attention_text_cases.py: the real collectors, faked inputs)
is built with the ``ui_language`` setting unset, ``en`` and ``zh``:

- unset and ``en``: title, summary, detail, id and ``dispatch.message`` are exactly what
  they were before the text moved into tables (tests/fixtures/attention_text_en.json,
  recorded from the code before the change);
- ``zh``: title, summary and detail are the ``_TEXT_ZH`` entries (and core/carriers/ssh
  ``_WORDS_ZH``, core/bots/record_hashes ``WORDS_ZH``) with the values filled in, values
  from the source unchanged; no fixed English sentence of the tables is left in them;
- the language changes nothing but those three fields: ids, ``dispatch.message``,
  ``dispatch.context``, tier, source and brain are the same in both.
"""
from __future__ import annotations

import json
import re
import string
from pathlib import Path

import pytest

from core import attention_authority as aa
from core.bots import ledger, record_hashes
from core.carriers import ssh
from hive import ssh_provisioner as sp
from schemas.todo import TODO_LIFECYCLE
from tests.attention_text_cases import CASES

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "attention_text_en.json")
                    .read_text(encoding="utf-8"))
_CJK = re.compile(r"[　-〿぀-ヿ㐀-䶿一-鿿가-힯＀-￯]")
TEXT = ("title", "summary", "detail")


class _Config:
    def __init__(self, value):
        self.value = value

    def get(self, key, default=None):
        assert key == "ui_language"
        return self.value


def _set_language(monkeypatch, value):
    from core import app_config_manager
    monkeypatch.setattr(app_config_manager.AppConfigManager, "instance",
                        classmethod(lambda cls: _Config(value)))


def _build(name, monkeypatch, where: Path, language):
    _set_language(monkeypatch, language)
    where.mkdir(parents=True, exist_ok=True)
    items = CASES[name](monkeypatch, where)
    assert items, name
    out = []
    for it in items:
        d = json.loads(json.dumps(it.to_dict(), ensure_ascii=False, default=str)
                       .replace(str(where), "<tmp>"))
        d["message"] = d["dispatch"]["message"]
        out.append(d)
    return out


def z(key, **fmt):
    return aa._TEXT_ZH[key].format(**fmt)


def w(key, **fmt):
    return ssh._WORDS_ZH[key].format(**fmt)


RS = z("run_from_session", run="Fix the parser", session="Planning chat")
Q = z("hive_kind_question")
NOBODY = z("ship_who_nobody")
WOKEN = z("ship_who_woken", n=3)
SO = {n: z("so_summary", n=n) for n in (1, 2)}
REPO = z("ship_repo_fallback")
DAYS_P, DAYS_O = TODO_LIFECYCLE["stale_pending_days"], TODO_LIFECYCLE["stale_overdue_days"]
_DRIFT = [(z(f"drift_title_{k}"), f"SELF.md · {z(f'drift_tail_{k}')}",
           z("drift_detail_unrecorded" if k == "unrecorded" else "drift_detail_changed", name="SELF.md"))
          for k in ("untouched", "edited", "unrecorded")]
_DID = {sp.LIMIT: w("did_limit", n=sp.RESTARTS_PER_HOUR), sp.STOPPED_BY_PERSON: w("did_stopped_by_person"),
        sp.LOW_DISK: w("did_low_disk", gb=sp.MIN_FREE_GB), sp.MISSING: w("did_missing"),
        sp.LEAVE: w("did_leave"), sp.RUNNING: w("did_running"), sp.RESTARTED: w("did_restarted"),
        sp.FAILED: w("did_failed"), "other": ""}
_DISK = w("health_disk_used", words=w("health_disk", free=3, need=sp.MIN_FREE_GB),
          used=w("usage", used=50, hive=20, cache=10, other=20))


def _ssh(name, title_key, detail):
    return (w(title_key, name=name), z("ssh_summary", name=name), detail)


def _bot_words(*kinds):
    return z("list_sep").join(record_hashes.WORDS_ZH[k] for k in kinds)


def _cred(why_key, failed, last):
    return (z("cred_title"), last,
            aa._one_line(z("cred_detail", why=z(why_key), failed=failed, last=last), 400))


#: case -> the (title, summary, detail) of each item it builds, in Chinese
ZH = {
    "escalation_block": [(z("esc_title_block"), "Which DB to use?", "Two stores disagree.")],
    "escalation_consult": [(z("esc_title_consult"), "Which DB to use?", "Two stores disagree.")],
    "governance_counted": [("Always X", z("gov_summary_seen", n=4), "AGENT R2")],
    "governance_untitled": [(z("gov_title_fallback", id="GC8"), z("gov_summary_repeated"), "")],
    "run_decision": [(z("run_title_decision"), "Add a flag", "")],
    "run_stopped": [(z("run_title_stopped"), "Add a flag", "budget")],
    "run_user_stopped": [(z("run_title_user_stopped"), "Add a flag", "user_stop")],
    "run_worktree": [(z("run_title_worktree"), "Add a flag", "git said no")],
    "run_idle": [(z("run_title_idle"), "Add a flag", "")],
    "run_abandoned": [(z("run_title_abandoned"), "Add a flag", "")],
    "job_failing": [(z("job_title_failing"), z("job_summary_failing", name="Nightly scan", n=5), "boom")],
    "job_auth": [(z("job_title_auth"), z("job_summary_auth", name="Nightly scan", n=4), "boom")],
    "db_in_place": [(z("db_title_in_place", store="config.json"),
                     z("db_summary_in_place", path="<tmp>/config.json"), "config.json did not parse")],
    "db_settings_file": [(z("db_title_file", store="secrets.json"),
                          z("db_summary_file", path="<tmp>/secrets.json.corrupt-1"), z("db_reason_default"))],
    "db_database": [(z("db_title_database"), z("db_summary_database", path="<tmp>/data.db.corrupt-1"),
                     z("db_reason_default"))],
    "job_digest": [(z("digest_title", owner="Alpha"), "Trend scan",
                    z("digest_detail", job="Trend scan", owner="Alpha"))],
    "local_root_one": [(z("root_title_one", brain="Alpha", name="repo0"), "repo0",
                        z("root_detail_one", path="/src/repo0", brain="Alpha"))],
    "local_root_many": [(z("root_title_other", brain="Alpha", n=3), "repo0, repo1, repo2",
                         z("root_detail_other", n=3, brain="Alpha"))],
    "local_root_more": [(z("root_title_other", brain="Alpha", n=3),
                         z("root_summary_more", names="repo0, repo1", more=1),
                         z("root_detail_other", n=3, brain="Alpha"))],
    "template_drift": _DRIFT,
    "brain_skill": [(z("skill_title", skill="s_ddd-x", brain="Alpha"),
                     z("skill_summary_one", brain="Alpha", skill="s_ddd-x", n=1), z("skill_detail")),
                    (z("skill_title", skill="s_ddd-y", brain="Beta"),
                     z("skill_summary_other", brain="Beta", skill="s_ddd-y", n=2), z("skill_detail"))],
    "context_staging": [(z("staged_title", name="TOOLS.md"), z("staged_summary_one", name="TOOLS.md", n=1),
                         z("staged_detail", name="TOOLS.md")),
                        (z("staged_title", name="USER.md"), z("staged_summary_other", name="USER.md", n=2),
                         z("staged_detail", name="USER.md"))],
    "swarm_out_wait_escalated": [(z("wait_title_escalated", kind=Q), RS, "Needs a human")],
    "swarm_out_wait_class": [(z("wait_title_person", kind=z("hive_kind_approval")), RS,
                              z("wait_why_class", cls="push"))],
    "swarm_out_wait_unknown_class": [(z("wait_title_person", kind=Q), RS, z("wait_why_unknown"))],
    "swarm_out_wait_cannot": [(z("wait_title_person", kind=Q), RS,
                               z("wait_why_cannot", why="it names a local file"))],
    "swarm_out_wait_gone": [(z("wait_title_gone", kind=Q), RS, z("wait_why_gone"))],
    "swarm_out_summaries": [(z("so_questions_one", n=1), SO[1], z("so_questions_detail")),
                            (z("so_refused_one", n=1), SO[1], z("so_refused_detail")),
                            (z("so_decide_other", n=2), SO[2], z("so_decide_detail")),
                            (z("so_cleanup_one", n=1), SO[1], z("so_cleanup_detail"))],
    "swarm_out_summaries_plural": [(z("so_questions_other", n=2), SO[2], z("so_questions_detail")),
                                   (z("so_refused_other", n=2), SO[2], z("so_refused_detail")),
                                   (z("so_decide_other", n=2), SO[2], z("so_decide_detail")),
                                   (z("so_cleanup_other", n=2), SO[2], z("so_cleanup_detail"))],
    "swarm_out_stuck": [(z("stuck_title"), RS, z("stuck_detail", n=3, stage="running", silent=s))
                        for s in ("", z("stuck_silent", m=12), z("stuck_quiet", m=30))],
    "swarm_out_ask": [(z("ask_title"), z("ask_summary", run="Fix the parser"),
                       z("ask_detail", decide="Keep the parser change?", where="123412341234, a.py",
                         judgment="Looks right", why="Touches the API")),
                      (z("ask_title"), z("ask_summary", run="Fix the parser"),
                       z("ask_detail", decide="", where=z("ask_where_host"), judgment="", why=""))],
    "ship_red_nobody": [(z("ship_red_title_nobody"),
                         z("ship_red_summary", name="app", word=z("ship_red_word_red"), sha="0123456789ab"),
                         z("ship_red_detail_nobody"))],
    "ship_red_woken": [(z("ship_red_title_woken"),
                        z("ship_red_summary", name=REPO, word=z("ship_red_word_infra"), sha="0123456789ab"),
                        z("ship_red_detail_woken", n=3))],
    "ship_diverged": [(z("ship_diverged_title"), z("ship_diverged_summary", name="app", sha="0123456789ab"),
                       z("ship_diverged_detail", who=NOBODY, name="app", branch="main")),
                      (z("ship_diverged_title"), z("ship_diverged_summary_rewrite", name=REPO),
                       z("ship_diverged_detail", who=WOKEN, name=REPO, branch="main"))],
    "ship_scans": [(z("ship_unknown_title"), z("ship_unknown_summary", name="app", landing="L7"),
                    z("ship_unknown_detail", who=NOBODY, name="app", unknown="{secret}", landing="L7")),
                   (z("ship_missing_title"), z("ship_held_by_scan", name="app", landing="L7"),
                    z("ship_missing_detail", who=WOKEN, name="app", missing="gitleaks")),
                   (z("ship_not_run_title"), z("ship_not_run_summary", name="app", landing="L7"),
                    z("ship_not_run_detail_saved", who=NOBODY, name="app", landing="L7")),
                   (z("ship_not_run_title"), z("ship_not_run_summary", name="app", landing="L7"),
                    z("ship_not_run_detail_unsaved", who=NOBODY, name="app", landing="L7")),
                   (z("ship_found_title"), z("ship_held_by_scan", name="app", landing="L7"),
                    z("ship_found_detail", who=NOBODY, name="app", landing="L7"))],
    "ship_hold": [(z("ship_hold_title"), "app · 123412341234", "Is this safe?")],
    "ship_delivery": [(z("ship_delivery_title"), "app · deliver · 123412341234", "exit 1")],
    "toolkit_profiles": [(z("toolkit_title"), "profile x.yaml: bad key", "profile x.yaml: bad key")],
    "build_workspace": [(z("build_workspace_title"), "run_1 (brazil)", "refused")],
    "todos_one": [(z("todo_title_pending_one", n=1, days=DAYS_P), z("todo_summary", n=1), z("todo_detail")),
                  (z("todo_title_overdue_one", n=1, days=DAYS_O), z("todo_summary", n=1), z("todo_detail"))],
    "todos_many": [(z("todo_title_pending_other", n=3, days=DAYS_P), z("todo_summary", n=3), z("todo_detail")),
                   (z("todo_title_overdue_other", n=2, days=DAYS_O), z("todo_summary", n=2), z("todo_detail"))],
    "aws_needs_login": [(z("aws_title_needs_login"), "123456789012", "Run aws sso login."),
                        (z("hive_short_one", n=1), "123456789012", z("hive_short_detail"))],
    "aws_mismatch": [(z("aws_title_mismatch"), "123456789012", "Run aws sso login."),
                     (z("hive_short_other", n=2), "123456789012", z("hive_short_detail"))],
    "aws_cannot_build": [(z("hive_cannot_build"), "", "No quota.")],
    "ssh_blocked": [_ssh("box0", "unreachable_title", w("unreachable_detail")),
                    _ssh("box1", "disk_title", w("no_task", why=_DISK)),
                    _ssh("box2", "crash_title", w("no_task", why=w("health_crash", n=4))),
                    _ssh("box3", "cert_title", w("cert_detail", fix=w("on_machine"))),
                    _ssh("box4", "unreadable_title", w("unreadable_detail", fix=w("on_machine"))),
                    _ssh("box5", "old_title", w("old_detail")),
                    _ssh("box6", "other_title", w("other_detail", reason="weird"))],
    "ssh_blocked_hint": [_ssh("box0", "cert_title", w("cert_detail", fix=w("on_machine_hint", hint="mwinit -o"))),
                         _ssh("box1", "unreadable_title",
                              w("unreadable_detail", fix=w("on_machine_hint", hint="mwinit -o")))],
    "ssh_host_cert": [_ssh("box0", "host_cert_title",
                           w("host_cert_detail", name="box0", fix=w("host_fix_hint", hint="mwinit -s")))],
    "ssh_host_cert_no_hint": [_ssh("box0", "host_cert_title", w("host_cert_detail", name="box0", fix=w("host_fix")))],
    "ssh_hive_silent": [_ssh("box0", "silent_title", "".join(x for x in (w("silent_lead"), did, w("silent_log")) if x))
                        for did in _DID.values()],
    "ssh_cert_soon": [(z("ssh_cert_soon_title", name="box0", m=10), z("ssh_summary", name="box0"),
                       z("ssh_cert_soon_detail_one", m=10, n=1, fix=z("ssh_cert_fix"))),
                      (z("ssh_cert_soon_title", name="box0", m=10), z("ssh_summary", name="box0"),
                       z("ssh_cert_soon_detail_other", m=10, n=2, fix=z("ssh_cert_fix_hint", hint="mwinit -o")))],
    "inbox": [(z("inbox_auth", label="Slack"), "Slack · slack-1", "401"),
              (z("inbox_auth_fix", label="GitHub", fix="gh auth login"), "GitHub · gh-1", "401"),
              (z("inbox_stalled", label="Slack", when="2026-01-02 03:04"), "Slack · slack-2", "timeout"),
              (z("inbox_stalled_fix", label="Slack", when="2026-01-02 03:04", fix="mwinit"), "Slack · slack-3",
               "timeout")],
    "bots": [(z("bot_review_title", name="Digest Bot"), z("bot_summary", name="Digest Bot"), "Approve the SOP?"),
             (z("bot_changed_title", name="Digest Bot", what=_bot_words("policy", "goal")),
              z("bot_summary", name="Digest Bot"), z("bot_changed_detail")),
             (z("bot_failing_title", name="Digest Bot", n=ledger.FAILURE_STREAK),
              z("bot_failing_summary", name="Digest Bot"), "model refused"),
             (z("bot_input_title", what="workspace-a", fix="sign in again"), z("bot_input_summary", kind="slack"),
              "token expired · " + z("bot_input_fix", fix="sign in again")),
             (z("bot_input_title", what="slack", fix=z("bot_input_fix_default")), z("bot_input_summary", kind="slack"),
              z("bot_input_fix", fix=z("bot_input_fix_default")))],
    "bots_more": [(z("bot_review_title", name="Digest Bot"), z("bot_summary_more", name="Digest Bot", more=2),
                   "Approve the SOP?"),
                  (z("bot_changed_title", name="Digest Bot",
                     what=_bot_words("accepted", "state", "watch", "definition", "visibility")),
                   z("bot_summary", name="Digest Bot"), z("bot_changed_detail"))],
    "ingestion_events": [(z("cdf_title_stalled"), "S2 queue has not moved for 3h", "S2 queue has not moved for 3h")]
                        + [(z(f"cdf_title_{k}"), f"about {k}",
                            json.dumps({"summary": f"about {k}", "reason": "r", "prompt": "Add it."}))
                           for k in ("missing_section", "restored_orphan", "poison", "user_race",
                                     "writer_unknown", "id_collision")],
    "ingestion_credentials_aws": [_cred("cred_why_aws", "认知沉淀、会话摘要、job.custom",
                                        "NoCredentialsError: no AWS credentials")],
    "ingestion_credentials_key": [_cred("cred_why_key", "OS Eval 评审、认知沉淀", "key expired")],
    "repeat_class": [(z("repeat_title"),
                      aa._one_line(z("repeat_summary", cid="C12", title="Skips the review", n=3, since="2026-12-01")),
                      "Skips the review")],
}


def test_every_case_has_its_expectations():
    assert set(ZH) == set(CASES) == set(GOLDEN)


@pytest.mark.parametrize("language", ["", "en"])
@pytest.mark.parametrize("name", sorted(CASES))
def test_english_is_what_it_was(name, language, monkeypatch, tmp_path):
    got = _build(name, monkeypatch, tmp_path, language)
    want = GOLDEN[name]
    assert [{f: it[f] for f in ("id", *TEXT, "message")} for it in got] == want


@pytest.mark.parametrize("name", sorted(CASES))
def test_chinese_text_and_nothing_else_changes(name, monkeypatch, tmp_path):
    en = _build(name, monkeypatch, tmp_path / "en", "en")
    zh = _build(name, monkeypatch, tmp_path / "zh", "zh")
    assert [tuple(it[f] for f in TEXT) for it in zh] == ZH[name]
    # the language reaches the three text fields only
    keep = ("id", "source", "tier", "brain", "dispatch", "handler")
    assert [{f: it[f] for f in keep} for it in zh] == [{f: it[f] for f in keep} for it in en]


def _fragments():
    """Every fixed English run of words in the tables (the text between placeholders)."""
    out = set()
    for table in (aa._TEXT_EN, ssh._WORDS_EN, record_hashes.WORDS_EN):
        for value in table.values():
            for literal, *_ in string.Formatter().parse(value):
                piece = literal.strip(" .:;,·—()\"'")
                if len(piece) >= 12 and piece.count(" ") >= 2:
                    out.add(piece)
    return out


@pytest.mark.parametrize("name", sorted(CASES))
def test_no_fixed_english_left_in_chinese(name, monkeypatch, tmp_path):
    fragments = _fragments()
    for it in _build(name, monkeypatch, tmp_path, "zh"):
        for f in TEXT:
            left = [p for p in fragments if p in it[f]]
            assert not left, (name, f, it[f], left)


def test_tables_are_paired():
    for en, zh in ((aa._TEXT_EN, aa._TEXT_ZH), (ssh._WORDS_EN, ssh._WORDS_ZH),
                   (record_hashes.WORDS_EN, record_hashes.WORDS_ZH)):
        assert set(en) == set(zh)
        for key in en:
            fields = [{f for _l, f, _s, _c in string.Formatter().parse(t[key]) if f is not None}
                      for t in (en, zh)]
            assert fields[0] == fields[1], key
            assert not _CJK.search(en[key]), key
    assert record_hashes.WORDS is record_hashes.WORDS_EN   # the Bot's own status reason


def test_a_language_change_reaches_the_next_read(monkeypatch, tmp_path):
    """Nothing keeps a built item between reads: collect() after a switch is in the new
    language (the overlay, the agent's Need You sense and the Brain counts all call it)."""
    from core import context_staging as cs
    monkeypatch.setattr(cs, "pending", lambda: [{"id": "st1", "file": "TOOLS.md"}])
    monkeypatch.setattr(cs, "place", lambda rec: rec["file"])
    for language, title in (("en", aa._TEXT_EN), ("zh", aa._TEXT_ZH), ("", aa._TEXT_EN)):
        _set_language(monkeypatch, language)
        items = [it for it in aa.collect(tmp_path).items if it.source == "context_staging"]
        assert [it.title for it in items] == [title["staged_title"].format(name="TOOLS.md")]


def test_one_read_is_in_one_language(monkeypatch, tmp_path):
    """The language is read once per collect(): a switch while it runs shows at the next
    read, never as a mix within one."""
    from core import context_staging as cs
    from core import ui_language
    monkeypatch.setattr(cs, "pending", lambda: [{"id": "st1", "file": "TOOLS.md"}])
    monkeypatch.setattr(cs, "place", lambda rec: rec["file"])
    answers = iter(["zh"] + ["en"] * 1000)    # the setting flips right after the first read
    monkeypatch.setattr(ui_language, "ui_language", lambda: next(answers))
    items = [it for it in aa.collect(tmp_path).items if it.source == "context_staging"]
    assert [(it.title, it.summary, it.detail) for it in items] == [
        (z("staged_title", name="TOOLS.md"), z("staged_summary_one", name="TOOLS.md", n=1),
         z("staged_detail", name="TOOLS.md"))]
