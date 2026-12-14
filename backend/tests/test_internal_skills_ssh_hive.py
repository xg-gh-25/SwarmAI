"""A Brain whose Project Agent names internal toolchain skills runs on an SSH machine, and
only there (core/brain_sync module doc; design docs/design/2026-11-24-swarm-out-ssh-machine.md).

Questions these tests answer:
- does such a Brain's package carry its internal toolchain skills, and a Brain that does
  not use them still leave them home (one package, one digest per Brain)?
- does an SSH-machine Hive (``SWARMAI_CARRIER=ssh``) keep them, pin the Project Agent and
  compute the host's revision and digest, while a cloud Hive (EC2, Elastic Workers) drops
  them and refuses the pin as a definition problem?
- does the host push such a package only to a Hive its own record says is an SSH machine
  that reaches the private network, refusing any other before anything is sent, a Swarm
  Run's frozen package included?
- does placement keep such a task off every other Hive, the refusal naming why?
- does the host's message for a refused pin name its kind from the Hive's fixed code,
  never showing the Hive's text, and keep an older Hive's message when there is no code?
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
import yaml

from core import brain_sync as bs
from core import brain_sync_host as host
from core import project_agent_session as pas
from core.internal_toolkit import PRIVATE_SKILL_PREFIX
from core.project_agent import internal_skills, revision
from tests.test_project_agent_session import async_client  # noqa: F401 — the fixture (person key)

INTERNAL = PRIVATE_SKILL_PREFIX + "example-build"
UNUSED = PRIVATE_SKILL_PREFIX + "example-unlisted"
PUBLIC = "s_corp-release"
DEF = {
    "schema": 2, "status": "reviewed",
    "modes": [
        {"id": "research", "when": "a question", "profile": "research"},
        {"id": "build", "when": "a build", "profile": "direct", "skills": [INTERNAL, PUBLIC]},
    ],
    "default_mode": "research",
}
SSH_CFG = {"ssh_host": "dev-dsk-test.example.com", "remote_port": 18321, "local_port": 28411,
           "reaches_private": True}


def _skill(b: Path, name: str, extra: dict[str, str] | None = None) -> None:
    d = b / "4-capabilities" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n# {name}\n")
    for rel, body in (extra or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(body)


def _brain(ws: Path, doc: dict | None = None, name: str = "Corp") -> Path:
    b = ws / "Projects" / name
    (b / "2-understanding").mkdir(parents=True)
    (b / "2-understanding" / "PRODUCT.md").write_text("# PRODUCT\n")
    (b / ".project.json").write_text("{}")
    _skill(b, INTERNAL, {"scripts/run.py": "print('build')\n"})
    _skill(b, UNUSED)
    _skill(b, PUBLIC)
    (b / "project-agent.yaml").write_text(yaml.safe_dump(doc or DEF))
    return b


def _hive_env(monkeypatch, carrier: str | None) -> None:
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    if carrier is None:
        monkeypatch.delenv("SWARMAI_CARRIER", raising=False)
    else:
        monkeypatch.setenv("SWARMAI_CARRIER", carrier)


def _send(b: Path, hive_ws: Path) -> tuple[dict[str, bytes], str]:
    """The host packs *b*; the Hive (its environment set by the test) unpacks and installs."""
    files = bs.collect(b, general=False)
    digest = bs.content_digest(files)
    got = bs.unpack(bs.pack(files), False, digest)
    bs.install(hive_ws, b.name, got, digest)
    return files, digest


# ── what travels ─────────────────────────────────────────────────────────────

def test_a_brain_that_uses_internal_skills_carries_them_and_one_that_does_not_leaves_them_home(tmp_path):
    b = _brain(tmp_path / "host")
    assert internal_skills(b) == [INTERNAL]
    files = bs.collect(b, general=False)
    # the internal skill a mode names travels with the Brain; the one no mode names stays home
    for rel in (f"4-capabilities/{INTERNAL}/SKILL.md", f"4-capabilities/{INTERNAL}/scripts/run.py",
                f"4-capabilities/{PUBLIC}/SKILL.md"):
        assert rel in files
    assert f"4-capabilities/{UNUSED}/SKILL.md" not in files
    assert bs.internal_members(bs.pack(files)) == [f"4-capabilities/{INTERNAL}/SKILL.md",
                                                   f"4-capabilities/{INTERNAL}/scripts/run.py"]

    plain = _brain(tmp_path / "host2", {**DEF, "modes": [DEF["modes"][0]]})
    assert internal_skills(plain) == []
    files = bs.collect(plain, general=False)
    assert f"4-capabilities/{PUBLIC}/SKILL.md" in files
    assert not [r for r in files if r.split("/")[1:2] and r.split("/")[1] in (INTERNAL, UNUSED)]
    assert bs.internal_members(bs.pack(files)) == []


# ── the Hive's side ──────────────────────────────────────────────────────────

def test_an_ssh_machine_keeps_them_pins_the_agent_and_computes_the_hosts_revision(tmp_path, monkeypatch):
    b = _brain(tmp_path / "host")
    host_rev = revision(b)
    _hive_env(monkeypatch, "ssh")
    hive_ws = tmp_path / "hive"
    files, digest = _send(b, hive_ws)
    hb = hive_ws / "Projects" / "Corp"
    assert (hb / "4-capabilities" / INTERNAL / "scripts" / "run.py").read_text() == "print('build')\n"
    # the revision covers the internal skill's files, so it is the host's only when they arrived
    assert revision(hb) == host_rev and host_rev is not None
    pin = pas.make_pin(hive_ws, "Corp", "build", host_rev)
    assert pin["revision"] == host_rev and pin["mode"] == "build"
    # the Hive's own count of its files agrees: no spurious "restore" at the next dispatch
    state = bs.installed_state(hive_ws, "Corp")
    assert state["digest"] == digest and state["current_digest"] == digest and state["changed_files"] == 0

    # a later package without them removes the copies the earlier one wrote
    (b / "project-agent.yaml").write_text(yaml.safe_dump({**DEF, "modes": [DEF["modes"][0]]}))
    _files, digest2 = _send(b, hive_ws)
    assert not (hb / "4-capabilities" / INTERNAL).joinpath("SKILL.md").exists()
    assert bs.installed_state(hive_ws, "Corp")["current_digest"] == digest2


def test_the_revision_without_the_internal_files_differs(tmp_path):
    """What made the old failure: a Hive without the skill's files computes another revision."""
    b = _brain(tmp_path / "host")
    rev = revision(b)
    (b / "4-capabilities" / INTERNAL / "scripts" / "run.py").write_text("print('changed')\n")
    assert revision(b) != rev


@pytest.mark.parametrize("carrier", [None, "agentcore"])          # EC2, Elastic Workers
def test_a_cloud_hive_drops_them_and_refuses_the_pin_as_a_definition_problem(tmp_path, monkeypatch, carrier):
    b = _brain(tmp_path / "host")
    host_rev = revision(b)
    _hive_env(monkeypatch, carrier)
    monkeypatch.setattr(bs, "_journal_install", lambda root: None)
    hive_ws = tmp_path / "hive"
    old = hive_ws / "Projects" / "Corp" / "4-capabilities" / INTERNAL
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("planted\n")
    files = bs.collect(b, general=False)
    got = bs.unpack(bs.pack(files), False, bs.content_digest(files))
    assert not [r for r in got if bs.stays_home(r)]
    bs.install(hive_ws, "Corp", got, bs.content_digest(files))
    assert not (old / "SKILL.md").exists()
    with pytest.raises(pas.PinError) as e:
        pas.make_pin(hive_ws, "Corp", "build", host_rev)
    assert e.value.code == pas.PIN_DEFINITION


# ── the host's side: where such a package may go ─────────────────────────────

def _ssh(**over) -> dict:
    return {"id": "s1", "name": "dev-dsk", "carrier": "ssh", "carrier_config": json.dumps({**SSH_CFG, **over})}


def test_only_an_ssh_machine_that_reaches_the_private_network_receives_them():
    from core.carriers.base import RunHandle
    assert host.receives_internal(_ssh())
    assert not host.receives_internal(_ssh(reaches_private=False))
    # placement's default for a record without the key is not taken: it must say so
    silent = {k: v for k, v in SSH_CFG.items() if k != "reaches_private"}
    assert not host.receives_internal({**_ssh(), "carrier_config": json.dumps(silent)})
    assert not host.receives_internal(_ssh(reaches_private="yes"))
    assert not host.receives_internal(_ssh(ssh_host=None))                       # unusable settings
    assert not host.receives_internal({"id": "i1", "name": "ec2-one", "carrier": "ec2"})
    assert not host.receives_internal({"id": "i1", "name": "ec2-one"})           # a row from before the column
    assert not host.receives_internal({**_ssh(), "carrier_config": "{not json"})  # unreadable settings
    elastic = RunHandle("agentcore", "rt", 1, "run-1")
    assert not host.receives_internal({"name": "elastic", "carrier": "ssh", "_handle": elastic,
                                       "carrier_config": json.dumps(SSH_CFG)})


def _push_recorder(monkeypatch) -> list[str]:
    from core.carriers import registry
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        return httpx.Response(200, json={"digest": request.headers["x-brain-digest"],
                                         "installed_at": "2026-12-14T07:13:00Z"})

    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    return sent


@pytest.mark.parametrize("inst", [{"id": "i1", "name": "ec2-one", "carrier": "ec2"},
                                  {"id": "s2", "name": "lab-box", "carrier": "ssh",
                                   "carrier_config": json.dumps({**SSH_CFG, "reaches_private": False})}])
def test_the_host_refuses_such_a_package_for_any_other_hive_before_sending(tmp_path, monkeypatch, inst):
    ws = tmp_path / "host"
    _brain(ws)
    sent = _push_recorder(monkeypatch)
    with pytest.raises(host.SyncRefused) as e:
        asyncio.run(host.sync(inst, "Corp", ws))
    msg = str(e.value)
    assert INTERNAL in msg and "reaches the private network" in msg and inst["name"] in msg
    assert "nothing was sent" in msg
    assert sent == []
    # a Swarm Run's frozen package is checked the same way, from its own members
    files = bs.collect(ws / "Projects" / "Corp", general=False)
    frozen = (bs.pack(files), bs.content_digest(files), len(files))
    with pytest.raises(host.SyncRefused):
        asyncio.run(host.sync(inst, "Corp", ws, package=frozen))
    assert sent == []


def test_the_host_pushes_it_to_an_ssh_machine_and_a_plain_brain_anywhere(tmp_path, monkeypatch):
    ws = tmp_path / "host"
    _brain(ws)
    _brain(ws, {**DEF, "modes": [DEF["modes"][0]]}, name="Plain")
    sent = _push_recorder(monkeypatch)
    out = asyncio.run(host.sync(_ssh(), "Corp", ws))
    assert out["digest"] == host.local_brain(ws, "Corp")["digest"] and sent == ["/api/hive/brains/Corp"]
    asyncio.run(host.sync({"id": "i1", "name": "ec2-one", "carrier": "ec2"}, "Plain", ws))
    assert sent[-1] == "/api/hive/brains/Plain"


def test_the_console_says_why_such_a_brain_is_not_sent_to_a_cloud_hive(tmp_path):
    ws = tmp_path / "host"
    _brain(ws)
    local = host.local_brain(ws, "Corp")
    assert local["internal_skills"] == [INTERNAL]
    row = host._row(local, None, True, internal_ok=False)
    assert not row["syncable"] and not row["dispatchable"]
    assert any("internal toolchain skills" in r and INTERNAL in r for r in row["reasons"])
    ok = host._row(local, None, True, internal_ok=True)
    assert ok["syncable"] and not any("internal toolchain" in r for r in ok["reasons"])


# ── placement ────────────────────────────────────────────────────────────────

def test_a_task_needing_them_is_placed_only_where_they_go_and_refused_naming_why(tmp_path, monkeypatch):
    from core import swarm_out as so
    from core import task_spec as ts
    from core.carriers.base import TIER_ELASTIC, TIER_WARM, Needs, Offer
    from core.carriers.placement import place
    b = _brain(tmp_path / "host")
    why = ts.private_needs(b, "research", {"skills": []}, "", "")       # any mode's internal skill counts
    assert len(why) == 1 and INTERNAL in why[0] and "internal toolchain skill" in why[0]
    offers = [Offer("ec2", "i1", "ec2-one", TIER_WARM), Offer("agentcore", "rt", "elastic", TIER_ELASTIC),
              Offer("ssh", "s1", "dev-dsk", TIER_WARM, reaches_private=True),
              Offer("ssh", "s2", "lab-box", TIER_WARM, reaches_private=False)]
    got = place(Needs(private=tuple(why)), offers)
    assert got.offer.name == "dev-dsk" and not got.candidates
    assert ("ec2-one", "private") in got.skipped and ("elastic", "private") in got.skipped
    assert ("lab-box", "private") in got.skipped
    named = place(Needs(private=tuple(why), named="ec2-one"), offers)
    assert named.offer is None
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path)
    err = asyncio.run(so._placement_refused("Corp", "T", named, "none", True, tuple(why)))
    assert isinstance(err, so.SwarmOutRefused) and err.private
    assert INTERNAL in str(err) and "ec2-one: private" in str(err) and "nothing was sent" in str(err)
    assert "update the Hive" not in str(err)
    plain = _brain(tmp_path / "host2", {**DEF, "modes": [DEF["modes"][0]]}, name="Plain")
    assert ts.private_needs(plain, "research", {"skills": []}, "", "") == []


# ── a refused pin: its kind, in the host's words ─────────────────────────────

def test_each_pin_refusal_has_its_own_code(tmp_path, monkeypatch):
    monkeypatch.setattr("core.project_agent_ddd.policy_texts", lambda d: [], raising=False)
    ws = tmp_path / "ws"
    b = _brain(ws)
    rev = revision(b)
    cases = [(("Nope",), pas.PIN_UNKNOWN_BRAIN), (("../etc",), pas.PIN_UNKNOWN_BRAIN),
             (("Corp", "nope", rev), pas.PIN_UNKNOWN_MODE), (("Corp", "build", "stale"), pas.PIN_REVISION)]
    for args, code in cases:
        with pytest.raises(pas.PinError) as e:
            pas.make_pin(ws, *args)
        assert e.value.code == code, args
    with pytest.raises(pas.PinError) as e:
        pas.make_pin(ws, "Corp", "build", rev, execution={"how": "teleport"})
    assert e.value.code == pas.PIN_EXECUTION
    (b / "project-agent.yaml").write_text("- not a mapping\n")
    with pytest.raises(pas.PinError) as e:
        pas.make_pin(ws, "Corp")
    assert e.value.code == pas.PIN_UNREADABLE
    (b / "project-agent.yaml").write_text(yaml.safe_dump({**DEF, "default_mode": "x"}))
    with pytest.raises(pas.PinError) as e:
        pas.make_pin(ws, "Corp")
    assert e.value.code == pas.PIN_DEFINITION
    assert {c for _a, c in cases} | {pas.PIN_EXECUTION, pas.PIN_UNREADABLE, pas.PIN_DEFINITION} <= pas.PIN_CODES


def test_a_pin_error_without_a_kind_is_uncoded_and_every_correction_names_its_kind():
    assert pas.PinError("x").code is None
    import inspect
    src = inspect.getsource(pas.advance_pipeline_pin)
    assert src.count("raise PinError(") == src.count("PIN_CORRECTION)")


@pytest.mark.asyncio
@pytest.mark.parametrize("agent,code", [
    ({"brain": "Corp", "mode": "build"}, pas.PIN_NO_REVISION),
    ({"brain": "Nope", "mode": "build", "revision": "r" * 64}, pas.PIN_UNKNOWN_BRAIN),
    ({"brain": "Corp", "mode": "build", "revision": "stale"}, pas.PIN_REVISION),
    ({"brain": "Corp", "mode": "nope", "revision": None}, pas.PIN_UNKNOWN_MODE),
])
async def test_the_real_chat_route_answers_a_refused_pin_with_its_code(async_client, tmp_path, monkeypatch,
                                                                     agent, code):
    import core.project_registry as preg
    ws = tmp_path / "ws"
    b = _brain(ws)
    monkeypatch.setattr(preg, "get_swarmws", lambda: ws)
    agent = {**agent, "revision": revision(b) if agent.get("revision", "") is None else agent.get("revision")}
    if agent["revision"] is None:
        agent.pop("revision")
    r = await async_client.post("/api/chat/stream", json={"agent_id": "default", "message": "hi",
                                                          "project_agent": agent})
    assert r.status_code == 400 and r.json()["code"] == code


@pytest.mark.asyncio
async def test_the_real_chat_route_codes_a_refused_correction(async_client, tmp_path, monkeypatch):
    async def none(*a, **k):
        return None
    async def no(*a, **k):
        return False
    from routers import chat as chat_router
    monkeypatch.setattr(chat_router.session_manager, "get_session", none)
    monkeypatch.setattr("core.swarm_out_remote.is_dispatched_hive_session", no)
    monkeypatch.setattr("database.db.sessions.get", none)
    r = await async_client.post("/api/chat/stream", json={
        "agent_id": "default", "message": "fix", "session_id": "s-none",
        "project_agent": {"brain": "Corp", "execution": {"how": "native"}}})
    assert r.status_code == 400 and r.json()["code"] == pas.PIN_CORRECTION


def test_the_hives_400_carries_the_code_as_its_code_field():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from core.exceptions import ValidationException
    from middleware.error_handler import setup_error_handlers
    app = FastAPI()
    setup_error_handlers(app)

    @app.get("/x")
    def x():
        raise ValidationException(message="Invalid Project Agent", detail="<b>hive text</b>",
                                  code=pas.PIN_REVISION)

    r = TestClient(app).get("/x")
    assert r.status_code == 400 and r.json()["code"] == pas.PIN_REVISION


AGENT = {"brain": "Corp", "mode": "build", "revision": "r" * 64}


class _Stream:
    def __init__(self, status: int, body: bytes):
        self.status_code, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def aiter_bytes(self):
        yield self._body


class _Client:
    def __init__(self, status: int, body: bytes):
        self._s = _Stream(status, body)

    def stream(self, method, url, json=None, timeout=None):
        return self._s


def _refusal(status: int, body: bytes) -> str:
    from core import swarm_out as so
    with pytest.raises(so.SwarmOutError) as e:
        asyncio.run(so._start_session(_Client(status, body), "m", None, AGENT))
    return str(e.value)


@pytest.mark.parametrize("code,says", [
    (pas.PIN_REVISION, "different revision of Corp's Project Agent"),
    (pas.PIN_DEFINITION, "Corp's Project Agent has problems there"),
    (pas.PIN_UNKNOWN_BRAIN, "no copy of the Brain Corp"),
    (pas.PIN_UNREADABLE, "cannot read its copy of Corp's Project Agent"),
    (pas.PIN_UNKNOWN_MODE, "has no mode 'build'"),
    (pas.PIN_GATES_CHANGED, "Corp's gates changed on the Hive"),
    (pas.PIN_EXECUTION, "cannot run the task the way this host decided"),
    (pas.PIN_NO_REVISION, "no revision of Corp's Project Agent"),
])
@pytest.mark.parametrize("status", [400, 422])
def test_the_hosts_message_names_the_kind_and_never_the_hives_text(code, says, status):
    body = json.dumps({"code": code, "message": "<b>hive text</b>", "detail": "<b>hive detail</b>"}).encode()
    msg = _refusal(status, body)
    assert says in msg and "the task was not sent" in msg
    assert "hive text" not in msg and "hive detail" not in msg


@pytest.mark.parametrize("body", [
    json.dumps({"code": "VALIDATION_FAILED", "detail": "<b>hive text</b>"}).encode(),   # an older Hive
    json.dumps({"detail": "<b>hive text</b>"}).encode(),
    json.dumps({"code": "PIN_{brain}", "detail": "x"}).encode(),                        # not a known code
    b"<html>not json</html>",
    b"{" + b" " * (70 * 1024) + b"}",                                                  # too long to read
])
def test_an_older_hive_without_a_code_keeps_todays_message(body):
    from core import swarm_out as so
    msg = _refusal(400, body)
    assert msg == so.PIN_REFUSED_UNCODED and "hive text" not in msg
