"""On a Hive, the Host's dispatch credential and a person's web login are told apart.

Question these tests answer: with the real HiveAuthMiddleware and CallerIdentityMiddleware
stacked as in ``main.py``, is a request made with the Host's key (``host`` / ``host-b``)
identified as ``hive`` and one made with a person's web login as ``person``, are both still
accepted, and is the environment pair classified by where the Hive runs (an SSH machine or
an AgentCore Hive: the Host's key; an EC2 Hive the access list has not reached: shared)?
"""
from __future__ import annotations

import base64

import bcrypt
import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

import middleware.hive_auth as ha
from middleware.caller_identity import CallerIdentityMiddleware
from middleware.hive_auth import HiveAuthMiddleware, login_caller_kind

_HOST_PASS = "host-token-AAAAAAAAAAAAAAAAAAAAAAAAAAAA"
_HOSTB_PASS = "hostb-token-CCCCCCCCCCCCCCCCCCCCCCCCCC"
_ALICE_PASS = "alice-token-BBBBBBBBBBBBBBBBBBBBBBBBBBB"


def _h(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(4)).decode()


def _basic(user: str, password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


async def _who(request):  # noqa: ANN001
    return JSONResponse({"kind": request.state.caller.kind})


def _client() -> TestClient:
    app = Starlette(routes=[Route("/api/swarm-out/dispatch", _who, methods=["POST", "GET"])])
    app.add_middleware(CallerIdentityMiddleware)  # inner, as in main.py
    app.add_middleware(HiveAuthMiddleware)
    return TestClient(app)


@pytest.fixture()
def hive(monkeypatch, tmp_path):
    from config import settings
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    monkeypatch.setattr(settings, "hive_user", "host", raising=False)
    monkeypatch.setattr(settings, "hive_pass_hash", _h(_HOST_PASS), raising=False)
    path = tmp_path / "hive-users"
    monkeypatch.setattr(ha, "ACCESS_LIST_PATH", str(path))
    return path


def test_dispatch_and_web_login_are_distinct_and_both_work(hive):
    hive.write_text(f"host {_h(_HOST_PASS)}\nhost-b {_h(_HOSTB_PASS)}\nalice {_h(_ALICE_PASS)}\n")
    client = _client()
    r = client.post("/api/swarm-out/dispatch", headers=_basic("host", _HOST_PASS))
    assert r.status_code == 200 and r.json() == {"kind": "hive"}
    r = client.post("/api/swarm-out/dispatch", headers=_basic("host-b", _HOSTB_PASS))
    assert r.status_code == 200 and r.json() == {"kind": "hive"}  # the rotated Host key
    r = client.get("/api/swarm-out/dispatch", headers=_basic("alice", _ALICE_PASS))
    assert r.status_code == 200 and r.json() == {"kind": "person"}
    # the two credentials are not interchangeable
    assert client.post("/api/swarm-out/dispatch",
                       headers=_basic("alice", _HOST_PASS)).status_code == 401
    assert client.post("/api/swarm-out/dispatch",
                       headers=_basic("host", _ALICE_PASS)).status_code == 401


def test_cached_login_keeps_its_class(hive):
    """The second request of a credential comes from the success cache: same class."""
    hive.write_text(f"host {_h(_HOST_PASS)}\nalice {_h(_ALICE_PASS)}\n")
    client = _client()
    for _ in range(2):
        assert client.post("/api/swarm-out/dispatch",
                           headers=_basic("alice", _ALICE_PASS)).json() == {"kind": "person"}
        assert client.post("/api/swarm-out/dispatch",
                           headers=_basic("host", _HOST_PASS)).json() == {"kind": "hive"}


@pytest.mark.parametrize("carrier,want", [("ssh", "hive"), ("agentcore", "hive"), (None, "hive")])
def test_environment_pair_is_classified_by_carrier(monkeypatch, carrier, want):
    """The environment pair is the Host's dispatch key on every carrier: on an EC2 Hive the
    access list has not reached yet too (its update moves the shared password to the
    person's ``admin`` entry); only an access-list login is a person's."""
    if carrier:
        monkeypatch.setenv("SWARMAI_CARRIER", carrier)
    else:
        monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    assert login_caller_kind("admin", from_access_list=False) == want
    assert login_caller_kind("host", from_access_list=False) == "hive"
    assert login_caller_kind("admin", from_access_list=True) == "person"


def test_ssh_machine_pair_is_hive_end_to_end(hive, monkeypatch):
    from config import settings
    monkeypatch.setenv("SWARMAI_CARRIER", "ssh")
    monkeypatch.setattr(settings, "hive_user", "admin", raising=False)
    monkeypatch.setattr(settings, "hive_pass_hash", _h(_ALICE_PASS), raising=False)
    # no access list file on an SSH machine
    r = _client().post("/api/swarm-out/dispatch", headers=_basic("admin", _ALICE_PASS))
    assert r.status_code == 200 and r.json() == {"kind": "hive"}


def test_refused_request_never_reaches_identity(hive):
    hive.write_text(f"host {_h(_HOST_PASS)}\n")
    r = _client().post("/api/swarm-out/dispatch")
    assert r.status_code == 401


def test_host_and_person_logins_split(monkeypatch):
    """The Host's key is ``hive`` and a person's access-list login is ``person``, and the
    Hive's Host-only routes (core/swarm_out_ops ``hive.serve.*``) take only the Host."""
    from core import caller_identity, caller_policy
    from core.caller_identity import CallerRefused
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    assert login_caller_kind("host", from_access_list=True) == "hive"
    assert login_caller_kind("host-b", from_access_list=True) == "hive"
    assert login_caller_kind("alice", from_access_list=True) == "person"
    assert login_caller_kind("admin", from_access_list=True) == "person"   # the old password, now a person's
    assert login_caller_kind("admin", from_access_list=False) == "hive"    # still the Host's, before the move
    for method, path in (("POST", "/api/hive/work"), ("PUT", "/api/hive/repos"),
                         ("PUT", "/api/hive/brains/B"), ("GET", "/api/hive/records/s1")):
        caller_policy._decide(method, path, caller_identity.HIVE)
        with pytest.raises(CallerRefused):
            caller_policy._decide(method, path, caller_identity.PERSON)
    # on a Hive the Host speaks for the person (it forwards what its person-only routes took)
    assert caller_identity.speaks_for_person(caller_identity.HIVE)
