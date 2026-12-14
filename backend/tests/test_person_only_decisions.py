"""The decisions only the person makes accept only the person, whichever way they are
reached; who-did-it comes from the caller; a missing decider never reads as the person
(core/caller_identity.py, docs/design/2026-11-30-caller-inventory.md).

Questions answered:
1. does each person-only function refuse an agent, a job, the system and no caller (and
   raise TypeError when no Caller is passed), before it records anything?
2. do the person-only routes refuse an agent's key on the full app, and does the person's
   key get past the check (no person key claimed: nobody can decide)?
3. are by / answered_by / resolved_by / origin / session ids the caller's, whatever the
   body says?
4. does a missing or unknown decider record stay "not the person" all the way to the hook?
5. is landing without tests never the run's own agent's to approve?
"""
from __future__ import annotations

import asyncio
import inspect

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from core import caller_identity
from core.caller_identity import HEADER, PERSON, Caller, NotThePerson
from tests.caller_helpers import AGENT, JOB, NOT_PERSON, with_caller


def _drive(gen):
    async def run():
        async for _ in gen:
            break
    asyncio.run(run())


def _person_only_calls(caller):
    """Each person-only decision function, called with *caller* (callables raise before any
    state is read when the caller is not the person)."""
    from core import context_staging, pipeline_human
    from core.eval_service import EvalService
    from core.ingestion import governed_edit
    from core.run_protocol.engine import RunEngine
    from core.session_router import SessionRouter
    from core.task_manager import TaskManager
    router = SessionRouter.__new__(SessionRouter)
    return {
        "question card answer": lambda: _drive(router.continue_with_answer("s", "{}", "t", caller=caller)),
        "action approval": lambda: _drive(router.continue_with_cmd_permission("s", "r", True, caller=caller)),
        "pipeline decision": lambda: pipeline_human.answer_from_dashboard("run_x", "q", "a", caller=caller),
        # the method itself (under the run's operation lock, which needs a real run)
        "confirm landed": lambda: RunEngine.confirm_landed_by_person.__wrapped__(None, {"": "abc"},
                                                                                 caller=caller),
        "adopt staged change": lambda: context_staging.adopt("rec", caller=caller),
        "discard staged change": lambda: context_staging.discard("rec", caller=caller),
        "withdraw knowledge": lambda: governed_edit.redact("a#b#c", "why", caller=caller),
        "governance decision": lambda: EvalService.decide_governance(None, "p", "accept", caller=caller),
        "judge label": lambda: EvalService.record_calibration(None, "s", "agree", caller=caller),
        "task question answer": lambda: asyncio.run(TaskManager.send_message(None, "t", "m", caller=caller)),
        "require_person": lambda: caller_identity.require_person(caller, "x"),
    }


@pytest.mark.parametrize("caller", NOT_PERSON, ids=lambda c: c.kind)
def test_person_only_functions_refuse_non_person(caller):
    for name, call in _person_only_calls(caller).items():
        with pytest.raises(NotThePerson):
            call()
        # not passing a Caller (a string "person" included) is an error, never the person
    for name, call in _person_only_calls("person").items():
        with pytest.raises(TypeError):
            call()


def test_person_only_functions_take_no_default_caller():
    from core import context_staging, pipeline_human
    from core.eval_service import EvalService
    from core.ingestion import governed_edit
    from core.run_protocol.engine import RunEngine
    from core.session_router import SessionRouter
    from core.task_manager import TaskManager
    for fn in (SessionRouter.continue_with_answer, SessionRouter.continue_with_cmd_permission,
               pipeline_human.answer_from_dashboard, RunEngine.confirm_landed_by_person,
               context_staging.adopt, context_staging.discard, governed_edit.redact,
               EvalService.decide_governance, EvalService.record_calibration, TaskManager.send_message):
        param = inspect.signature(fn).parameters["caller"]
        assert param.default is inspect.Parameter.empty, fn
        assert param.kind is inspect.Parameter.KEYWORD_ONLY, fn


def test_the_person_and_the_host_on_a_hive_speak_for_the_person(monkeypatch):
    assert caller_identity.speaks_for_person(PERSON)
    monkeypatch.setenv("SWARMAI_MODE", "daemon")
    assert not caller_identity.speaks_for_person(caller_identity.HIVE)
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert caller_identity.speaks_for_person(caller_identity.HIVE)
    for c in NOT_PERSON + (Caller("agent", "s", restricted=True),):
        assert not caller_identity.speaks_for_person(c)


#: (method, path, body) of person-only routes, each refused before anything is read
PERSON_ROUTES = [
    ("POST", "/api/pipelines/run_x/decision", {"request_id": "q", "option_id": "a"}),
    ("POST", "/api/pipelines/run_x/confirm-landed", {"commits": {"": "abc"}}),
    ("POST", "/api/chat/answer-question", {"agent_id": "default", "session_id": "s", "tool_use_id": "t",
                                           "answers": {"q": "a"}}),
    ("POST", "/api/chat/cmd-permission-continue", {"session_id": "s", "request_id": "r", "decision": "approve"}),
    ("POST", "/api/context-staging/rec1/adopt", None),
    ("POST", "/api/context-staging/rec1/discard", None),
    ("POST", "/api/ingestion/redact", {"anchor": "a#b#c", "reason": "r"}),
    ("PUT", "/api/ingestion/cognition-health/verdicts/unit1", {"verdict": "useful"}),
    ("POST", "/api/eval/governance/decision", {"proposal_id": "p", "decision": "accept"}),
    ("POST", "/api/eval/calibration", {"session_id": "s", "human": "agree"}),
    ("PUT", "/api/settings", {"theme": "dark"}),
    ("POST", "/api/system/auth-method", {"method": "bedrock_api_key"}),
    ("POST", "/api/system/backup", None),
    ("PUT", "/api/agents/default", {"name": "x"}),
    ("POST", "/api/swarm-out/sessions/hand-over", {"from_session": "a", "to_session": "b"}),
    ("POST", "/api/swarm-out/asks/h/s/r/answer", {"decision": "approve"}),
    ("POST", "/api/hive/instances", {}),
    ("POST", "/api/aws-account/connect", {}),
    ("POST", "/api/bots/b1/pause", None),
    ("POST", "/api/tasks/t1/message", {"message": "yes"}),
    ("POST", "/shutdown", None),
    # the Needs You cards' own decisions (design 2026-12-14-needs-you-direct-actions)
    ("POST", "/api/escalations/P/esc_x/decide", {"option": "0"}),
    ("PATCH", "/api/pipelines/run_x/cancel", None),
    ("PATCH", "/api/pipelines/run_x/resume", None),
    ("POST", "/api/context-template-drift/SELF.md/apply", None),
    ("POST", "/api/context-template-drift/SELF.md/replace", {"template_sha256": "a" * 64}),
    ("POST", "/api/context-template-drift/SELF.md/resolve", None),
    ("POST", "/api/ddd/brains/B/kept-skill-copies/s_ddd-manager/keep", None),
    ("POST", "/api/ddd/brains/B/kept-skill-copies/s_ddd-manager/let-go", None),
    ("POST", "/api/ddd/brains/B/local-roots/remove", {"path": "/nowhere"}),
    ("POST", "/api/ddd/brains/B/local-roots/keep", {"path": "/nowhere"}),
    ("POST", "/api/ship/release/person", {"repo": "/nowhere", "landing": "l1"}),
    ("POST", "/api/todos/t_x/keep", None),
    ("POST", "/api/todos/t_x/mark-cancelled", None),
    ("POST", "/api/db-recovery/recover", {"isolated_path": "/nowhere/data.db.corrupt-x"}),
    ("POST", "/api/db-recovery/discard", {"isolated_path": "/nowhere/data.db.corrupt-x"}),
]


@pytest.fixture(scope="module")
def full_app():
    from main import app
    return TestClient(app, base_url="http://127.0.0.1:18321", raise_server_exceptions=False)


def test_person_only_routes_refuse_agent_key(full_app):
    agent = caller_identity.agent_key("sess-person-only-routes")
    job = caller_identity.issue_job("job-person-only-routes")
    try:
        for method, path, body in PERSON_ROUTES:
            for key in (agent, job):
                r = full_app.request(method, path, headers={HEADER: key}, json=body)
                assert r.status_code == 403, (method, path, r.status_code, r.text[:300])
            # no credential at all: the middleware's 401, before the route
            assert full_app.request(method, path, json=body).status_code == 401, path
    finally:
        caller_identity.revoke(job)
        caller_identity.revoke_agent("sess-person-only-routes")


def test_the_person_gets_past_the_check(full_app, monkeypatch):
    """The person's key is not refused by the caller check (the route may refuse for its
    own reasons: no such run, a stale request)."""
    person = caller_identity.start_person()
    for method, path, body in PERSON_ROUTES:
        if path in ("/shutdown", "/api/system/backup", "/api/hive/instances", "/api/aws-account/connect",
                    "/api/system/auth-method", "/api/settings", "/api/agents/default", "/api/bots/b1/pause",
                    "/api/eval/governance/decision", "/api/eval/calibration",
                    "/api/ingestion/cognition-health/verdicts/unit1", "/api/swarm-out/asks/h/s/r/answer",
                    "/api/swarm-out/sessions/hand-over", "/api/ingestion/redact",
                    "/api/context-template-drift/SELF.md/apply",
                    "/api/context-template-drift/SELF.md/resolve"):
            continue   # these would act for real; their check is the same require_person
        r = full_app.request(method, path, headers={HEADER: person}, json=body)
        assert r.status_code != 403 or "person's decision" not in r.text, (path, r.text[:200])


def test_identity_fields_come_from_the_caller(monkeypatch):
    from routers import chat, swarm_out as so_router
    from schemas.message import ChatRequest

    class Req:
        def __init__(self, caller):
            self.state = type("S", (), {"caller": caller})()

    # whose words a chat message is
    body_host = ChatRequest(agent_id="default", message="m", origin="host")
    body_plain = ChatRequest(agent_id="default", message="m")
    assert chat._input_origin(Req(PERSON), body_host) == "person"
    assert chat._input_origin(Req(PERSON), body_plain) == "person"
    for c in (AGENT, JOB):
        assert chat._input_origin(Req(c), body_plain) == "system"
        assert chat._input_origin(Req(c), body_host) == "system"
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert chat._input_origin(Req(caller_identity.HIVE), body_host) == "host"
    assert chat._input_origin(Req(caller_identity.HIVE), body_plain) == "person"
    monkeypatch.setenv("SWARMAI_MODE", "daemon")

    # Swarm Out: the actor and its session are the caller's
    body = so_router.ActorBody(by="person", session=None, why="w")
    a = so_router._actor(Req(Caller("agent", "sess-1234567890ab")), body)
    assert (a.by, a.session) == ("agent", "sess-1234567890ab")
    with pytest.raises(HTTPException) as e:
        so_router._session_of(Req(Caller("agent", "sess-mine")), "sess-other")
    assert e.value.status_code == 403
    assert so_router._session_of(Req(Caller("agent", "sess-mine")), "sess-mine") == "sess-mine"
    assert so_router._session_of(Req(PERSON), "sess-named") == "sess-named"
    with pytest.raises(HTTPException):
        so_router._session_of(Req(JOB), "sess-named")
    p = so_router._actor(Req(PERSON), so_router.ActorBody(by="agent", why="w"))
    assert p.by == "person"
    # a dispatch's first record line names who sent it
    dbody = so_router.DispatchBody(title="t", task="x", brain="B", revision="r", session="sess-mine")
    args = so_router._dispatch_args(dbody, Req(Caller("agent", "sess-mine")))
    assert (args["dispatched_by"], args["dispatched_from"]) == ("agent", "sess-mine")
    assert so_router._dispatch_args(so_router.DispatchBody(title="t", task="x", brain="B", revision="r"),
                                    Req(PERSON))["dispatched_by"] == "person"

    # an escalation's resolver is the caller, whatever the body says
    from core import escalation
    from routers import escalations
    seen = {}
    monkeypatch.setattr(escalations, "load_escalation", lambda *a: type("E", (), {"status": "open"})())
    monkeypatch.setattr(escalations, "resolve", lambda esc, resolution, resolved_by: seen.setdefault("by", resolved_by) or esc)
    monkeypatch.setattr(escalations, "save_escalation", lambda *a: None)
    monkeypatch.setattr(escalations, "build_sse_event", lambda e: {})
    app = FastAPI()
    app.include_router(escalations.router)
    holder = with_caller(app, AGENT)
    client = TestClient(app, raise_server_exceptions=False)
    client.post("/api/escalations/P/e1/resolve", json={"resolution": "yes", "resolved_by": "user"})
    assert seen["by"] == "agent:sess-test-agent"
    seen.clear()
    holder["caller"] = PERSON
    client.post("/api/escalations/P/e1/resolve", json={"resolution": "yes"})
    assert seen["by"] == "user"
    assert "resolved_by" not in inspect.signature(escalation.resolve).parameters or \
        inspect.signature(escalation.resolve).parameters["resolved_by"].default is inspect.Parameter.empty


def test_missing_decider_never_reads_as_person():
    from core import pipeline_human, security_hooks
    from core.ask_question_manager import AskQuestionManager
    from core.permission_manager import PermissionManager
    from core.run_protocol import decision, landing

    pm = PermissionManager.__new__(PermissionManager)
    pm._decided_by = {}
    pm._permission_results = {}
    pm._permission_events = {}
    assert pm.pop_decided_by("never-decided") is None
    with pytest.raises(TypeError):
        pm.set_permission_decision("r1", "approve")
    with pytest.raises(ValueError):
        pm.set_permission_decision("r1", "approve", "agent")

    aqm = AskQuestionManager()
    with pytest.raises(TypeError):
        aqm.set_answer("t1", {"q": "a"})
    with pytest.raises(ValueError):
        aqm.set_answer("t1", {"q": "a"}, "agent")
    assert aqm.pop_answered_by("t1") is None

    with pytest.raises(ValueError):
        security_hooks.record_land_approval("tu", "cmd", by=None)
    with pytest.raises(TypeError):
        security_hooks.record_land_approval("tu", "cmd")
    assert security_hooks.consume_land_approval("tu", "cmd") is None

    # a channel's unattended pick or no record never answers a pipeline decision
    assert pipeline_human.record_card_answer("s", {"q": "a"}, "auto") == []
    assert pipeline_human.record_card_answer("s", {"q": "a"}, None) == []
    with pytest.raises(TypeError):
        decision.answer({"request_id": "q", "options": [{"id": "a"}]}, request_id="q", option_id="a")
    with pytest.raises(TypeError):
        landing.approve_from_event(None, "q", now=0, at="t")
    with pytest.raises(landing.LandingError):
        landing.approve_from_event(None, "q", now=0, at="t", authorized_by="agent")


def test_bridge_answers_name_their_decider():
    import json
    from core.swarm_out_bridge import Bridge, _Mirrored
    bridge = Bridge.__new__(Bridge)
    m = _Mirrored("sess-1", "question")
    raw = json.dumps({"request_id": "k1", "answers": {"q": "a"}}).encode()
    got, why = bridge._valid("k1", m, raw, {"questions": [{"question": "q"}]})
    assert got is None and why == "no_option"
    raw = json.dumps({"request_id": "k1", "answers": {"q": "a"}, "answered_by": "person"}).encode()
    got, why = bridge._valid("k1", m, raw, {"questions": [{"question": "q"}]})
    assert got == {"answers": {"q": "a"}, "by": "person"}


def test_land_skip_tests_not_self_approved():
    from core import approval_class
    from core.security_hooks import AGENT_AUTHORIZED_ACTIONS
    assert "land_skip_tests" not in AGENT_AUTHORIZED_ACTIONS
    assert "land" in AGENT_AUTHORIZED_ACTIONS
    # it is asked: the person approves it, or on a Hive the dispatching session (a run
    # authorization is a class the host answers for)
    assert approval_class.for_rule("v1_authorization") == approval_class.RUN_AUTHORIZATION
    assert approval_class.RUN_AUTHORIZATION in approval_class.HOST_CLASSES


def test_ops_table_decides_the_swarm_out_and_hive_routes(monkeypatch):
    from core import caller_policy
    from core.caller_identity import CallerRefused
    # a person-only change: the person only
    caller_policy._decide("POST", "/api/hive/instances", PERSON)
    for c in NOT_PERSON:
        with pytest.raises(CallerRefused):
            caller_policy._decide("POST", "/api/hive/instances", c)
    # the owner agent's change: an agent may
    caller_policy._decide("POST", "/api/swarm-out/runs/so_0123456789ab/stop", AGENT)
    # a person's read: an agent's or a job's key is refused, a keyless read is not identified
    with pytest.raises(CallerRefused):
        caller_policy._decide("GET", "/api/hive/instances", AGENT)
    caller_policy._decide("GET", "/api/hive/instances", caller_identity.NONE)
    # the credentials route needs a credential
    with pytest.raises(CallerRefused):
        caller_policy._decide("GET", "/api/aws-account/credentials", caller_identity.NONE)
    caller_policy._decide("GET", "/api/aws-account/credentials", AGENT)
    # a route the Host calls on a Hive: the Host only, never a person's web login
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    caller_policy._decide("POST", "/api/hive/work", caller_identity.HIVE)
    for c in (PERSON, AGENT, caller_identity.NONE):
        with pytest.raises(CallerRefused):
            caller_policy._decide("POST", "/api/hive/work", c)
