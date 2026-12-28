"""What waits for the person's sign-in goes on by itself once it is back, and one sign-in is
one Needs You item.

- ``core.aws_account`` keeps when an ended sign-in came back (``signed_in_at``), also over a
  network outage in between; a network failure alone is no sign-in.
- ``jobs.scheduler.is_job_due``: a job whose last run failed for the sign-in runs once per
  return, whatever its streak and its schedule.
- the Inbox reads an expired channel again at once.
- ``attention_authority``: a stale or offline credentials failure asks for nothing, and the
  items one command ends are one.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core import attention_authority as aa
from core import aws_account
from core.attention_authority import AttentionItem, AttentionResult

NOW = datetime(2026, 12, 27, 5, tzinfo=timezone.utc)


@pytest.fixture
def account(monkeypatch):
    """A record in memory, a resolver that fails as told, and no STS."""
    store = {"rec": {"source": "ada", "account_id": "1", "region": "us-east-1",
                     "state": aws_account.CONNECTED}, "fail": None}
    creds = aws_account.Creds("AK", "s", None, datetime.now(timezone.utc) + timedelta(hours=1))

    def resolver(_rec):
        if store["fail"]:
            raise store["fail"]
        return creds
    monkeypatch.setattr(aws_account, "get_record", lambda: dict(store["rec"]))
    monkeypatch.setattr(aws_account, "is_hive_mode", lambda: False)
    monkeypatch.setattr(aws_account, "_update_record", lambda **f: store["rec"].update(f))
    monkeypatch.setitem(aws_account._RESOLVERS, "ada", resolver)
    monkeypatch.setattr(aws_account, "_sts_identity", lambda c, r: {"Account": "1", "Arn": "a"})
    monkeypatch.setattr(aws_account, "_cache", None)
    monkeypatch.setattr(aws_account, "_verified", {})
    monkeypatch.setattr(aws_account, "_note_issued", lambda k, c: None)
    monkeypatch.setattr(aws_account, "remediation_method", lambda config=None: "ada_account")
    return store


def _check(store, fail=None):
    store["fail"] = fail
    aws_account._cache = None
    return aws_account.auth_check()


def test_the_return_of_an_ended_sign_in_is_kept_and_a_network_failure_is_none(account):
    offline = aws_account.AccountError("ada_timeout", "x")
    assert _check(account) == "valid" and aws_account.signed_in_at() is None
    assert _check(account, offline) == "unknown"
    assert _check(account) == "valid" and aws_account.signed_in_at() is None
    assert _check(account, aws_account.NeedsLogin("x")) == "expired" and aws_account.sign_in_lost()
    assert _check(account, offline) == "unknown"        # expired, then offline, then back
    before = datetime.now(timezone.utc)
    assert _check(account) == "valid" and not aws_account.sign_in_lost()
    first = aws_account.signed_in_at()
    assert first >= before
    assert _check(account) == "valid" and aws_account.signed_in_at() == first


def test_a_failure_before_the_account_answered_again_is_outdated(account, monkeypatch):
    account["rec"]["connected_since"] = NOW.isoformat()
    assert aws_account.failure_outdated(NOW - timedelta(minutes=1))
    assert not aws_account.failure_outdated(NOW + timedelta(minutes=1))
    account["rec"].update(state=aws_account.UNVERIFIED, error_kind="ada_timeout")
    assert aws_account.failure_outdated(NOW + timedelta(minutes=1)), "offline: not the person's"
    for kind in ("ada_not_found", "no_credentials", "verify_failed", "ada_failed", None):
        account["rec"].update(error_kind=kind)
        assert not aws_account.failure_outdated(NOW), "it may be the person's to fix"
    account["rec"].update(state=aws_account.CONNECTED)
    monkeypatch.setattr(aws_account, "get_chat_via", lambda config=None: "bedrock_key")
    assert not aws_account.failure_outdated(NOW - timedelta(minutes=1)), "a key has no part in it"
    account["rec"].update(state=aws_account.NEEDS_LOGIN)
    assert not aws_account.failure_outdated(NOW - timedelta(days=9))


def _job(streak, last_run, status="auth_failed"):
    from jobs.models import Job, JobState, SchedulerState
    job = Job(id="m", name="Monthly", type="script", schedule="0 6 1 * *", enabled=True)
    return job, SchedulerState(jobs={"m": JobState(last_status=status, last_run=last_run,
                                                   consecutive_auth_failures=streak)})


def test_a_monthly_job_runs_again_when_the_sign_in_is_back_not_next_month(monkeypatch):
    from jobs.scheduler import is_job_due
    back = datetime.now(timezone.utc) - timedelta(minutes=5)
    monkeypatch.setattr(aws_account, "signed_in_at", lambda: back)
    assert is_job_due(*_job(3, back - timedelta(hours=1)))
    assert is_job_due(*_job(9, back - timedelta(hours=30)))
    assert not is_job_due(*_job(3, back + timedelta(minutes=1))), "once per return"
    assert not is_job_due(*_job(0, back - timedelta(hours=1), status="failed"))
    monkeypatch.setattr(aws_account, "signed_in_at", lambda: None)
    assert not is_job_due(*_job(3, back - timedelta(hours=1)))


def test_the_fast_retries_are_not_used_up_while_the_account_cannot_answer(monkeypatch):
    from jobs.scheduler import is_job_due
    monkeypatch.setattr(aws_account, "signed_in_at", lambda: None)
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    monkeypatch.setattr(aws_account, "answers", lambda: False)
    assert not is_job_due(*_job(1, old))
    monkeypatch.setattr(aws_account, "get_chat_via", lambda config=None: "bedrock_key")
    assert is_job_due(*_job(1, old)), "a key does not go through the account"
    monkeypatch.setattr(aws_account, "get_chat_via", lambda config=None: "aws")
    monkeypatch.setattr(aws_account, "answers", lambda: True)
    assert is_job_due(*_job(1, old))


def test_a_run_that_reached_nothing_uses_up_no_retry():
    from jobs.executor import _update_job_state
    from jobs.models import JobResult
    from jobs.scheduler import is_job_due
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    job, state = _job(0, None)
    for _ in range(5):          # a monthly job, hours offline with credentials still cached
        _update_job_state(state, "m", JobResult(job_id="m", timestamp=old, status="auth_failed", unreached=True))
    assert state.jobs["m"].consecutive_auth_failures == 0 and is_job_due(job, state)


def test_a_key_aws_refuses_is_no_network_failure(account, monkeypatch):
    from botocore.exceptions import ClientError, EndpointConnectionError
    for exc, kind in ((ClientError({"Error": {"Code": "InvalidClientTokenId"}}, "GetCallerIdentity"), "verify_failed"),
                      (EndpointConnectionError(endpoint_url="x"), "unreachable")):
        def sts(c, r, exc=exc):
            raise exc
        monkeypatch.setattr(aws_account, "_sts_identity", sts)
        aws_account._verified.clear()
        assert _check(account) == "unknown" and account["rec"]["error_kind"] == kind


def test_a_changed_sign_in_method_keeps_that_the_sign_in_had_ended(monkeypatch):
    old = {"source": "ada", "account_id": "1", "derived": True, "state": aws_account.NEEDS_LOGIN}
    new = {"source": "profile", "account_id": "1", "derived": True, "profile": "p", "state": aws_account.UNVERIFIED}
    saved = []
    monkeypatch.setattr(aws_account, "get_record", lambda: dict(old))
    monkeypatch.setattr(aws_account, "derive_from_legacy", lambda config: (dict(new), None))
    monkeypatch.setattr(aws_account, "save_record", saved.append)
    aws_account.rederive({"auth_method": "sso"})
    assert saved[0]["login_lost"] is True


def test_an_expired_inbox_channel_is_read_again_at_once(monkeypatch):
    from core.inbox import runner
    monkeypatch.setattr(aws_account, "signed_in_at", lambda: NOW)
    row = {"id": "mail-x", "enabled": 1, "interval_s": 900, "health": "auth_failed",
           "last_attempt_at": (NOW - timedelta(minutes=1)).isoformat()}
    assert runner.due_sources([row], NOW + timedelta(seconds=1)) == [row]
    assert not runner.due_sources([{**row, "health": "ok"}], NOW + timedelta(seconds=1))
    later = {**row, "last_attempt_at": (NOW + timedelta(seconds=1)).isoformat()}
    assert not runner.due_sources([later], NOW + timedelta(seconds=2))


# ── one sign-in, one item ────────────────────────────────────────────────────

def _it(id_, source, kind, tier="blocking", **ctx):
    return AttentionItem(id=id_, source=source, tier=tier, brain=None, title=id_,
                         summary=ctx.pop("summary", id_), detail="d",
                         dispatch={"message": "m", "context": {"kind": kind, **ctx}})


MAIL = lambda: _it("inbox:mail", "inbox", "inbox_auth", summary="Mail · mail-1",  # noqa: E731
                   fix="Run mwinit -f; the Inbox then reads it again by itself")
CRUX = lambda: _it("bot-input:cr:crux", "bot", "bot_input_health", fix="run mwinit -f",  # noqa: E731
                   input="code_review", signin=True)
GH = lambda: _it("inbox:gh", "inbox", "inbox_auth", summary="GitHub · gh-1", fix="gh auth login")  # noqa: E731
CDF = lambda **c: _it("ingestion:needs_account", "ingestion", "aws_account", tier="review",  # noqa: E731
                      **{"settings_tab": "aws-account", **c})  # noqa: E731
LOGIN = lambda: _it("aws_account:needs_login", "aws_account", "aws_account")  # noqa: E731
OTHER = lambda: _it("aws_account:account_mismatch", "aws_account", "aws_account")  # noqa: E731


@pytest.mark.parametrize("items, left", [
    ([CDF(), LOGIN(), MAIL(), CRUX(), GH()], ["aws_account:needs_login", "inbox:gh"]),
    ([MAIL(), CRUX(), GH()], ["inbox:mail", "inbox:gh"]),
    ([MAIL()], ["inbox:mail"]),
    ([CDF()], ["ingestion:needs_account"]),
    ([CDF(settings_tab="ai-models"), LOGIN()], ["ingestion:needs_account", "aws_account:needs_login"]),
    ([CDF(region=True), LOGIN()], ["ingestion:needs_account", "aws_account:needs_login"]),
    ([CDF(), OTHER(), MAIL(), CRUX()], ["aws_account:account_mismatch", "inbox:mail"]),
    ([], []),
])
def test_what_one_sign_in_ends_is_one_item(monkeypatch, items, left):
    monkeypatch.setattr(aws_account, "sign_in_command", lambda: "mwinit -f")
    assert [i.id for i in aa._one_sign_in(items)] == left


def test_the_one_item_names_what_else_comes_back(monkeypatch):
    monkeypatch.setattr(aws_account, "sign_in_command", lambda: "mwinit -f")
    monkeypatch.setattr(aa, "_lang", lambda: "en")
    (kept,) = aa._one_sign_in([LOGIN(), MAIL(), CDF()])
    assert kept.detail == "d The same sign-in brings back: Mail, Cognitive Distillation."


def test_without_a_command_nothing_is_merged(monkeypatch):
    monkeypatch.setattr(aws_account, "sign_in_command", lambda: "")
    assert len(aa._one_sign_in([MAIL(), CRUX()])) == 2


def test_the_expired_account_says_the_command_to_run(account, monkeypatch):
    monkeypatch.setattr(aa, "_lang", lambda: "en")
    account["rec"]["state"] = aws_account.NEEDS_LOGIN
    (it,) = aa._collect_aws_account()
    assert it.title == "Sign in again: run mwinit -f" and "mwinit -f" in it.detail


@pytest.mark.parametrize("lost, failures, shown", [(False, [], True), (True, [], False),
                                                   (False, [{"source": "x", "at": "", "reason": ""}], False)])
def test_a_job_sign_in_failure_is_swarms_only_when_the_sign_in_works(monkeypatch, lost, failures, shown):
    import jobs.scheduler as sch
    from types import SimpleNamespace
    js = SimpleNamespace(consecutive_failures=0, consecutive_auth_failures=3, last_error="e", last_run=NOW,
                         last_status="auth_failed")
    monkeypatch.setattr(sch, "load_state", lambda: SimpleNamespace(jobs={"j": js}))
    monkeypatch.setattr(sch, "load_jobs", lambda: [SimpleNamespace(id="j", name="J")])
    monkeypatch.setattr(aws_account, "sign_in_lost", lambda: lost)
    monkeypatch.setattr(aa, "_background_failures", lambda: failures)
    items = aa._collect_jobs()
    assert bool(items) is shown
    if items:
        assert items[0].id == "job:j" and aa.handler_of(items[0]) == aa.HANDLER_AGENT
        monkeypatch.setattr(aws_account, "signed_in_at", lambda: NOW + timedelta(minutes=1))
        assert not aa._collect_jobs(), "it is about to run again: no fault yet"


@pytest.mark.parametrize("kind, works", [("unreachable", False), ("ada_timeout", False), ("ada_failed", True)])
def test_a_job_is_hidden_offline_and_not_for_a_failure_nothing_else_shows(account, monkeypatch, kind, works):
    monkeypatch.setattr(aa, "_background_failures", lambda: [])
    account["rec"].update(state=aws_account.UNVERIFIED, error_kind=kind)
    assert aa._sign_in_works() is works
    account["rec"].update(state=aws_account.NEEDS_LOGIN)
    assert aa._sign_in_works() is False
    monkeypatch.setattr(aws_account, "get_chat_via", lambda config=None: "bedrock_key")
    assert aa._sign_in_works() is True


def test_an_endpoint_not_reached_under_a_sign_in_error_is_offline(account):
    from botocore.exceptions import EndpointConnectionError
    exc = aws_account.AccountError("sso_failed", "x")
    exc.__cause__ = EndpointConnectionError(endpoint_url="x")
    _check(account, exc)
    assert account["rec"]["error_kind"] == "unreachable"


def test_collect_merges(monkeypatch, tmp_path):
    for name in [n for n in dir(aa) if n.startswith("_collect_")]:
        monkeypatch.setattr(aa, name, lambda *a, **k: [])
    monkeypatch.setattr(aa, "_collect_aws_account", lambda: [LOGIN()])
    monkeypatch.setattr(aa, "_collect_inbox_sources", lambda: [MAIL()])
    monkeypatch.setattr(aws_account, "sign_in_command", lambda: "mwinit -f")
    got: AttentionResult = aa.collect(tmp_path)
    assert [i.id for i in got.items] == ["aws_account:needs_login"] and got.counts["person"] == 1


def test_a_credentials_failure_from_before_the_return_raises_no_item(account, monkeypatch, tmp_path):
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE extraction_attempts(status,error,started_at,finished_at)")
    conn.execute("CREATE TABLE ingestion_s2_jobs(state,error)")
    conn.execute("INSERT INTO extraction_attempts VALUES('failed',?,?,?)",
                 ("JudgeCredentialsError: judge_unavailable:aws_credentials: NeedsLogin",
                  NOW.isoformat(), NOW.isoformat()))
    assert aa._judge_credentials(conn)
    account["rec"]["connected_since"] = (NOW + timedelta(minutes=1)).isoformat()
    assert aa._judge_credentials(conn) == ""
