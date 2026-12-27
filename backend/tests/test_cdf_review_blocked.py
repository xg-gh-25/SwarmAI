"""A session-review outage only the person can end reaches the person's sign-in item.

- When the session review (S7) has not reached the model for about an hour because the
  CLI could not load AWS credentials, or Bedrock refused the call for the region it
  comes from, while a review job waits, the existing sign-in item
  (``ingestion:needs_account``, kind ``aws_account``) is raised, worded for that cause.
- The stall that outage produces in the session-job queue is not sent to Swarm as well:
  Swarm's automatic run would fail on the same blocked model.
- A network blip (ENOTFOUND) raises no sign-in item; an outage shorter than an hour
  raises none either; the item clears only once a later S7 attempt got a reply from the
  model, never because another source recorded an attempt without calling the model.
- A lane held by memory pressure is logged once when held and once when released, and
  the stall names that hold as its reason (it stays Swarm's).
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

CREDENTIALS = ("RuntimeError: review failed: success: API Error: Could not load AWS credentials "
               "· Could not load credentials from any providers")
REGION = ("RuntimeError: review failed: success: API Error: 400 Access to Anthropic models is "
          "not allowed from unsupported countries, regions, or territories")
ENOTFOUND = ("RuntimeError: review failed: success: API Error: Can't reach the API server "
             "— check your internet or DNS (ENOTFOUND)")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "SwarmWS"))
    from core import attention_authority
    monkeypatch.setattr(attention_authority, "_background_failures", lambda: [])
    from core.ingestion import worker
    monkeypatch.setattr(worker, "_HOLDS", {})
    from core.ingestion import status       # this test process is no owner that started hours ago
    monkeypatch.setattr(status, "_owner_alive", lambda pid, started_at=None: True)
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.execute("INSERT OR REPLACE INTO ingestion_owner(id,epoch,pid,started_at) VALUES(1,1,?,?)",
                 (os.getpid(), _ago(hours=10)))
    conn.commit()
    yield conn
    conn.close()


def _ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def _attempt(conn, minutes_ago: float, status: str, error: str | None = None, source: str = "S7"):
    at = _ago(minutes=minutes_ago)
    conn.execute(
        "INSERT INTO extraction_attempts(attempt_id,source,evidence_range,extractor_version,"
        "started_at,finished_at,status,error) VALUES(?,?,'{}','v',?,?,?,?)",
        (f"attempt:{uuid.uuid4().hex}", source, at, at, status, error))
    conn.commit()


def _queued_job(conn, hours_ago: float = 6):
    """A review job requested long enough ago that the queue counts as stalled."""
    conn.execute("INSERT INTO ingestion_s2_jobs(session_id,reason,state,requested_at,next_attempt_at) "
                 "VALUES('s-1','session_end','queued',?,?)", (_ago(hours=hours_ago), _ago(minutes=-5)))
    conn.commit()


def _outage(conn, error: str, minutes: int):
    """S7 attempts failing with *error* every 5 minutes for *minutes*, newest 1 minute ago."""
    for back in range(minutes, 0, -5):
        _attempt(conn, back, "failed", error)
    _attempt(conn, 1, "failed", error)


def _items():
    from core import attention_authority
    return attention_authority._collect_ingestion()


def _account(items):
    return [i for i in items if i.id == "ingestion:needs_account"]


@pytest.mark.parametrize("error", [CREDENTIALS, REGION], ids=["credentials", "region"])
def test_an_hour_of_sign_in_or_region_failures_raises_the_sign_in_item(store, error):
    _attempt(store, 400, "ok")              # the review reached the model before the outage
    _queued_job(store)
    _outage(store, error, 75)
    items = _items()
    account = _account(items)
    assert len(account) == 1, [i.id for i in items]
    assert account[0].dispatch["context"]["kind"] == "aws_account"
    # the queue stall of the same cause is not handed to Swarm as well
    assert not [i for i in items if i.id == "ingestion:stalled"], [i.summary for i in items]


def test_the_region_block_is_worded_as_such(store, monkeypatch):
    from core import attention_authority
    monkeypatch.setattr(attention_authority, "_lang", lambda: "en")
    _queued_job(store)
    _outage(store, REGION, 75)
    item = _account(_items())[0]
    assert "region" in item.title.lower() and "region" in item.detail.lower()
    assert "region" in item.dispatch["message"].lower()
    assert "credentials are not working" not in item.title


def test_a_network_blip_raises_no_sign_in_item(store):
    _queued_job(store)
    _outage(store, ENOTFOUND, 120)
    items = _items()
    assert not _account(items)
    # it stays Swarm's: the stall is still reported
    assert [i for i in items if i.id == "ingestion:stalled"]


def test_less_than_an_hour_raises_nothing_yet(store):
    _queued_job(store)
    _outage(store, CREDENTIALS, 30)
    assert not _account(_items())


def test_no_waiting_review_raises_nothing(store):
    _outage(store, CREDENTIALS, 90)
    assert not _account(_items())


def test_a_later_reply_clears_it_but_an_attempt_without_the_model_does_not(store):
    _queued_job(store)
    _outage(store, CREDENTIALS, 90)
    assert _account(_items())
    _attempt(store, 0.5, "no_unit", source="S4")    # recorded without calling the model
    assert _account(_items())
    _attempt(store, 0.2, "no_unit")                 # the review got a reply, with no unit
    assert not _account(_items())


def test_a_blip_inside_the_outage_keeps_the_item(store):
    _queued_job(store)
    _outage(store, CREDENTIALS, 90)
    _attempt(store, 0.5, "failed", ENOTFOUND)
    assert _account(_items())


def test_a_failure_of_the_review_itself_shows_the_call_got_through(store):
    _queued_job(store)
    _outage(store, CREDENTIALS, 90)
    _attempt(store, 0.5, "failed", "RuntimeError: review failed: error_during_execution: Prompt is too long")
    assert not _account(_items())


def test_the_hour_counts_from_the_last_call_that_reached_the_model(store):
    _queued_job(store)
    _attempt(store, 180, "failed", CREDENTIALS)
    _attempt(store, 120, "failed", "RuntimeError: review failed: error_during_execution: Prompt is too long")
    _outage(store, CREDENTIALS, 30)
    assert not _account(_items())


def test_an_expired_sign_in_that_keeps_the_review_from_starting_raises_it(store, monkeypatch):
    from core.ingestion import worker
    monkeypatch.setattr(worker, "_can_fork_review", lambda: True)
    monkeypatch.setattr(worker, "_credentials_unavailable", lambda: True)
    _queued_job(store)
    job = {"session_id": "s-1", "project": None}
    with pytest.raises(worker.ReviewPostponed):
        worker.run_session_job(store, job)
    assert not _account(_items())                   # not an hour yet
    since = worker.credentials_hold()
    assert since is not None
    worker._HOLDS["review_credentials"] = (since - timedelta(minutes=61), "credentials")
    items = _items()
    assert _account(items) and not [i for i in items if i.id == "ingestion:stalled"]
    monkeypatch.setattr(worker, "_credentials_unavailable", lambda: False)
    from core.ingestion.sources import s7_review
    monkeypatch.setattr(s7_review, "review_session", lambda *a, **k: {"status": "skipped"})
    worker.run_session_job(store, job)              # the sign-in works again: the review starts
    assert worker.credentials_hold() is None and not _account(_items())


def _auth(monkeypatch, state: str):
    from core.ingestion import worker
    monkeypatch.setattr(worker, "_auth_state", lambda: state)


def test_the_hold_follows_the_sign_in_while_memory_keeps_the_review_waiting(store, monkeypatch):
    """A review held by memory never reaches its sign-in check: the hold still ends when
    the sign-in reads valid, survives an unknown sample, and a new expiry starts afresh."""
    from core.ingestion import worker
    _queued_job(store)
    worker._HOLDS["review_credentials"] = (datetime.now(timezone.utc) - timedelta(hours=2), "credentials")
    _auth(monkeypatch, "expired")
    assert _account(_items())
    _auth(monkeypatch, "unknown")                   # a blip in the sample: no flicker
    assert _account(_items())
    _auth(monkeypatch, "valid")                     # the person signed in again
    monkeypatch.setattr(worker, "_can_fork_review", lambda: False)
    with pytest.raises(worker.ReviewPostponed):
        worker.run_session_job(store, {"session_id": "s-1", "project": None})
    assert not _account(_items())
    _auth(monkeypatch, "expired")                   # a new expiry waits its own hour
    assert not _account(_items())
    assert datetime.now(timezone.utc) - worker.credentials_hold() < timedelta(minutes=1)


def test_the_hold_is_refreshed_even_with_no_review_waiting(store, monkeypatch):
    from core.ingestion import worker
    worker._HOLDS["review_credentials"] = (datetime.now(timezone.utc) - timedelta(hours=2), "credentials")
    _auth(monkeypatch, "valid")
    _items()                                        # no job queued: the read still sees the sign-in
    with worker._HOLDS_LOCK:
        assert "review_credentials" not in worker._HOLDS


def test_an_expiry_with_no_review_waiting_holds_nothing_yet(store, monkeypatch, caplog):
    from core.ingestion import worker
    caplog.set_level(logging.INFO, logger=worker.logger.name)
    _auth(monkeypatch, "expired")
    _items()                                        # nothing waits: no review is held
    assert worker._HOLDS.get("review_credentials") is None
    assert not [r for r in caplog.records if "sign-in expired" in r.getMessage()]
    _queued_job(store)                              # a review now waits: its hour starts
    assert not _account(_items())
    assert datetime.now(timezone.utc) - worker._HOLDS["review_credentials"][0] < timedelta(minutes=1)


def test_a_review_requested_after_the_queue_emptied_waits_its_own_hour(store, monkeypatch):
    from core.ingestion import worker
    _auth(monkeypatch, "expired")
    _queued_job(store)
    worker._HOLDS["review_credentials"] = (datetime.now(timezone.utc) - timedelta(hours=3), "credentials")
    assert _account(_items())
    store.execute("UPDATE ingestion_s2_jobs SET state='failed'")   # the queue empties
    store.commit()
    _items()
    store.execute("UPDATE ingestion_s2_jobs SET state='queued', requested_at=?",
                  (_ago(minutes=1),))               # a new request: a review waits again
    store.commit()
    assert not _account(_items())                   # it waits its own hour
    store.execute("UPDATE ingestion_s2_jobs SET requested_at=?", (_ago(minutes=61),))
    store.commit()
    item = _account(_items())[0]                    # its hour has passed
    since = worker._HOLDS["review_credentials"][0].strftime("%H:%M")
    assert f"the sign-in has read as expired since {since} UTC" in item.summary


def test_a_hold_the_job_thread_notes_survives_a_read_of_an_empty_queue(store, monkeypatch):
    """The reader reads the queue, then the hold: a job claimed in between notes its
    hold, and the reader must not end it for the queue it saw empty."""
    from core.ingestion import worker
    monkeypatch.setattr(worker, "_can_fork_review", lambda: True)
    _auth(monkeypatch, "expired")
    with pytest.raises(worker.ReviewPostponed):
        worker.run_session_job(store, {"session_id": "s-1", "project": None})
    since = worker.credentials_hold(waiting=False)
    assert since is not None and worker.credentials_hold(waiting=False) == since


def test_a_claimed_review_keeps_its_hold(store, monkeypatch):
    from core.ingestion import worker
    _auth(monkeypatch, "expired")
    _queued_job(store)
    store.execute("UPDATE ingestion_s2_jobs SET state='running'")   # between claim and postpone
    store.commit()
    worker._HOLDS["review_credentials"] = (datetime.now(timezone.utc) - timedelta(hours=3), "credentials")
    _items()
    assert worker._HOLDS.get("review_credentials") is not None


def test_the_hold_is_refreshed_while_the_extractor_names_the_cause(store, monkeypatch):
    from core import attention_authority
    from core.ingestion import worker
    monkeypatch.setattr(attention_authority, "_judge_credentials", lambda conn: "judge_unavailable:aws_credentials")
    _queued_job(store, hours_ago=0.1)               # no stall: only the sign-in read refreshes it
    worker._HOLDS["review_credentials"] = (datetime.now(timezone.utc) - timedelta(hours=2), "credentials")
    _auth(monkeypatch, "valid")
    assert _account(_items())                       # the extractor's own failure
    with worker._HOLDS_LOCK:
        assert "review_credentials" not in worker._HOLDS


def test_other_callers_credentials_failures_keep_the_sign_in_wording(store, monkeypatch):
    from core import attention_authority
    monkeypatch.setattr(attention_authority, "_lang", lambda: "en")
    monkeypatch.setattr(attention_authority, "_background_failures",
                        lambda: [{"source": "summarize.session", "reason": "NoCredentialsError"}])
    _queued_job(store)
    _outage(store, REGION, 75)
    item = _account(_items())[0]
    assert item.title == "Background cognition's Bedrock credentials are not working"
    assert "region" in item.detail.lower() and "aws sign-in" in item.detail.lower()
    assert "sign in again" in item.dispatch["message"] and "region" in item.dispatch["message"]


def test_a_review_cli_held_for_memory_is_logged_and_named(store, monkeypatch, caplog):
    from core.ingestion import worker
    from core.ingestion.status import stalls
    caplog.set_level(logging.INFO, logger=worker.logger.name)
    monkeypatch.setattr(worker, "_can_fork_review", lambda: False)
    _queued_job(store)
    store.execute("UPDATE ingestion_s2_jobs SET next_attempt_at=?", (_ago(hours=3),))
    store.commit()
    for _ in range(2):
        with pytest.raises(worker.ReviewPostponed):
            worker.run_session_job(store, {"session_id": "s-1", "project": None})
    held = [r for r in caplog.records if "held by memory pressure" in r.getMessage()]
    assert len(held) == 1
    assert "held by memory pressure" in " | ".join(stalls(store))


def _pressure(monkeypatch, level: str):
    from core.resource_monitor import resource_monitor
    monkeypatch.setattr(resource_monitor, "system_memory", lambda: SimpleNamespace(pressure_level=level))


def test_a_memory_hold_is_logged_once_and_named_by_the_stall(store, monkeypatch, caplog):
    from core.ingestion import worker
    from core.ingestion.status import stalls
    caplog.set_level(logging.INFO, logger=worker.logger.name)
    _queued_job(store)
    store.execute("UPDATE ingestion_s2_jobs SET next_attempt_at=?", (_ago(hours=3),))
    store.commit()

    _pressure(monkeypatch, "warning")
    assert not worker.ingestion_admission("session").run
    assert not worker.ingestion_admission("session").run
    held = [r for r in caplog.records if "held by memory pressure" in r.getMessage()]
    assert len(held) == 1 and "session" in held[0].getMessage()
    found = " | ".join(stalls(store))
    assert "session job due" in found and "held by memory pressure" in found, found
    # the stall stays Swarm's, and says why
    swarm = [i for i in _items() if i.id == "ingestion:stalled"]
    assert swarm and "held by memory pressure" in swarm[0].summary

    _pressure(monkeypatch, "normal")
    assert worker.ingestion_admission("session").run
    assert worker.ingestion_admission("session").run
    released = [r for r in caplog.records if "released" in r.getMessage()]
    assert len(released) == 1
    assert "held by memory pressure" not in " | ".join(stalls(store))
