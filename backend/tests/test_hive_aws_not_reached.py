"""A stop or start of an EC2 Hive that could not reach AWS says nothing about the Hive
(hive/provisioner ``_lifecycle_failed``, core/aws_account ``unreached``).

The incident: the idle stop ran while this computer's AWS sign-in had lapsed. Nothing was sent
to EC2, yet the Hive was marked ``error`` with the sign-in tool's own text on its card, and since
only a running Hive is stopped when idle, it ran on (and was paid for) until someone looked.

Questions answered: each way of not reaching AWS leaves the Hive as it was, so the next round
finds it; what AWS itself refused is still ``error``; a start AWS already took is never put back
to ``stopped``; a task waiting for the start is told at once, in words about this computer.
"""
from __future__ import annotations

import asyncio
import sqlite3
from unittest.mock import AsyncMock

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError, UnauthorizedSSOTokenError

from core import aws_account, hive_idle
from hive.provisioner import HiveProvisioner

LAPSED = aws_account.NeedsLogin("Midway has expired: run `mwinit -f`")
SSO = UnauthorizedSSOTokenError()
OFFLINE = EndpointConnectionError(endpoint_url="https://ec2.example.com")
RAN_OUT = ClientError({"Error": {"Code": "ExpiredToken", "Message": "expired"}}, "StopInstances")
REFUSED = ClientError({"Error": {"Code": "UnauthorizedOperation", "Message": "not allowed"}}, "StopInstances")


class _Ec2:
    def __init__(self, call=None, wait=None):
        self._call, self._wait, self.calls = call, wait, []

    def client(self, *_a, **_k):
        return self

    def _do(self, what):
        self.calls.append(what)
        if self._call:
            raise self._call

    def stop_instances(self, **_k):
        self._do("stop")

    def start_instances(self, **_k):
        self._do("start")

    def get_waiter(self, _name):
        return self

    def wait(self, **_k):
        if self._wait:
            raise self._wait


@pytest.fixture
def hive(tmp_path):
    db = tmp_path / "h.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE hive_instances (id TEXT, status TEXT, ec2_instance_id TEXT, region TEXT, "
                  "account_ref TEXT, error_message TEXT, updated_at TEXT, claim_boot TEXT, active_at TEXT, "
                  "cloudfront_dist_id TEXT)")

    def make(status, session, message=None):
        with sqlite3.connect(db) as c:
            c.execute("DELETE FROM hive_instances")
            c.execute("INSERT INTO hive_instances VALUES ('h', ?, 'i-1', 'us-east-1', 'swarmai', ?, '', NULL, NULL, '')",
                      (status, message))
        p = HiveProvisioner(db)
        p._get_account = AsyncMock(return_value={"id": "swarmai"})
        p._session = AsyncMock(side_effect=session) if isinstance(session, Exception) else AsyncMock(return_value=session)
        return p

    def row():
        with sqlite3.connect(db) as c:
            return c.execute("SELECT status, error_message FROM hive_instances").fetchone()
    return make, row


@pytest.mark.parametrize("session", [LAPSED, NoCredentialsError(), SSO, _Ec2(OFFLINE), _Ec2(RAN_OUT)],
                         ids=["lapsed", "no-credentials", "sso-profile", "offline", "ran-out"])
def test_a_stop_that_did_not_reach_aws_leaves_the_hive_running(hive, session):
    make, row = hive
    p = make("running", session)
    with pytest.raises(Exception):
        asyncio.run(p.stop("h"))
    assert row() == ("running", None), "the next idle round finds it and tries again"


def test_a_stop_aws_took_is_stopped_though_its_end_was_not_seen(hive):
    """Never back to running: a stopped instance answers nothing, which the idle stop reads as
    busy, and tasks would be sent to it."""
    make, row = hive
    p = make("running", _Ec2(wait=OFFLINE))
    asyncio.run(p.stop("h"))
    assert row() == ("stopped", None)


def test_a_restart_that_did_not_reach_aws_is_not_counted(hive, monkeypatch):
    from core import hive_pids
    make, row = hive
    monkeypatch.setattr(hive_pids, "_RECYCLED", {})
    for session, counted in ((LAPSED, 0), (_Ec2(REFUSED), 1)):
        p = make("stopping", session)
        hive_pids.count_recycle("h", 1000.0)
        asyncio.run(hive_idle._restart_counted(p, "h", 1000.0))
        assert len(hive_pids._RECYCLED["h"]) == counted
    assert row()[0] == "error"


@pytest.mark.parametrize("was", [("stopped", None), ("error", "Failed to become healthy after start")])
@pytest.mark.parametrize("session", [LAPSED, _Ec2(OFFLINE)], ids=["lapsed", "offline"])
def test_a_start_that_did_not_reach_aws_leaves_the_hive_as_it_was(hive, was, session):
    make, row = hive
    p = make(was[0], session, was[1])
    with pytest.raises(Exception):
        asyncio.run(p.start("h"))
    assert row() == was


def test_what_aws_refused_is_still_the_hives_error(hive):
    make, row = hive
    for status, what in (("running", "stop"), ("stopped", "start")):
        p = make(status, _Ec2(REFUSED))
        with pytest.raises(ClientError):
            asyncio.run(getattr(p, what)("h"))
        got, message = row()
        assert got == "error" and message.startswith(f"{what.capitalize()} failed: ") and "not allowed" in message


def test_a_start_aws_took_is_never_put_back_to_stopped(hive):
    """The instance may be running: 'stopped' would hide it from the idle stop."""
    make, row = hive
    p = make("stopped", _Ec2(wait=OFFLINE))
    with pytest.raises(EndpointConnectionError):
        asyncio.run(p.start("h"))
    assert row()[0] == "error"


def test_a_task_waiting_for_the_start_is_told_at_once_and_plainly(hive, monkeypatch):
    make, _row = hive
    p = make("stopped", LAPSED)
    monkeypatch.setattr(hive_idle, "_provisioner", lambda: p)
    monkeypatch.setattr(hive_idle, "hive_row", AsyncMock(return_value={"id": "h", "name": "hive-one", "status": "stopped"}))
    monkeypatch.setattr(hive_idle, "WAKE_POLL_S", 60)
    with pytest.raises(hive_idle.WakeError) as e:
        asyncio.run(asyncio.wait_for(hive_idle._bring_up("h"), 5))
    assert str(e.value) == ("Hive hive-one was not started: this computer's AWS sign-in has expired: "
                            "sign in again on the AWS account")


def test_a_lasting_account_fault_is_not_called_unreached():
    assert not aws_account.unreached(aws_account.AccountMismatch("1", "2"))
    assert not aws_account.unreached(ValueError("x")) and not aws_account.unreached(REFUSED)
    for code, expected in (("InvalidClientTokenId", False), ("AccessDenied", False), ("Throttling", True)):
        failed = aws_account.AccountError("unverified", "not confirmed")
        failed.__cause__ = ClientError({"Error": {"Code": code}}, "GetCallerIdentity")
        assert aws_account.unreached(failed) is expected, code
    assert "sign-in has expired" in aws_account.unreached_words(SSO)
