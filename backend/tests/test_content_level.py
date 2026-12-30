"""core/content_level: where a thing is kept decides where it may go.

Questions: with the person's switch on, is anything above public (a project with no level, one
marked internal or private; a file of Knowledge/Reports, Knowledge/Internal or such a project)
kept off EC2 Hives and Elastic Workers by every way out (placement, Brain sync, a frozen
package, named files, corrections, ``swarm_out exec``), and does a public project still go?
With it off, is nothing held that was not before? Does a project an internal repository or
unreadable bindings hold up stay up, whatever its field says? May only the person lower a
level (also by the routes that write a file by its path) or change the switch, and anyone raise
one? Does a Brain with an old .hive-ignore go nowhere but the person's own machine? Does what
is private, or a package for the outside of a project that is not public, stay whatever the
switch? Does nothing automatic write to the Library, nor file in a public project what is not
about it? Are duplicates and overrides found in both general folders, and does an entry keep its
history when its document moves between them?
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from core import brain_sync as bs, brain_sync_host as host, content_level as cl, swarm_out as so
from core.internal_toolkit import PRIVATE_SKILL_PREFIX
from core import task_files as tf, task_spec as ts
from core.carriers.base import TIER_ELASTIC, TIER_WARM, Needs, Offer
from core.carriers.placement import place
from tests.caller_helpers import AGENT, NOT_PERSON, PERSON, with_caller
from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401 — the fixture
from tests.test_internal_skills_ssh_hive import _push_recorder, _ssh
from tests.test_task_spec import _brain, _build, ws  # noqa: F401 — the fixture

EC2 = {"id": "i1", "name": "ec2-one", "carrier": "ec2"}
ELASTIC = {"id": "rt", "name": "elastic", "carrier": "agentcore"}
INTERNAL = ('bindings:\n  - repo: svc\n    kind: internal\n    clone: "ssh://git.example.test/pkg/Svc"\n'
            "    delivery_contract: {remote_kind: self-hosted-main, branch: main, review_path: local, "
            "auto_send: manual-push}\n")


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    from core.app_config_manager import AppConfigManager
    mgr = AppConfigManager(config_path=tmp_path / "cfg" / "config.json")
    monkeypatch.setattr(AppConfigManager, "_instance", mgr)
    return mgr


def _level(b: Path, level) -> Path:
    (b / ".project.json").write_text(json.dumps({"id": f"id-{b.name}", "name": b.name,
                                                 **({} if level is None else {"level": level})}))
    return b


def _write(ws: Path, *rels: str) -> None:
    for rel in rels:
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(rel)


def _placed(private: list[str]) -> set[str]:
    """Every location the task could be opened on, the failover's candidates included."""
    got = place(Needs(private=tuple(private)), [
        Offer("ec2", "i1", "ec2-one", TIER_WARM), Offer("agentcore", "rt", "elastic", TIER_ELASTIC),
        Offer("ssh", "s1", "mine", TIER_WARM, reaches_private=True)])
    return {o.name for o in (got.offer, *got.candidates) if o}


# ── the level of a place ─────────────────────────────────────────────────────

def test_the_level_of_each_place(ws):
    for on, unmarked in ((False, "public"), (True, "internal")):
        cl.set_public_only(on)
        b = _level(_brain(ws), None)
        assert cl.of_project(ws, "Lib") == unmarked == cl.of_path(ws, "Projects/Lib/a/b.md")
        for written, level in (("public", "public"), ("internal", "internal"), ("private", "private"),
                               ("secret", "internal"), (3, "internal")):
            _level(b, written)
            assert cl.of_project(ws, "Lib") == level
        for rel, level in (("Knowledge/Library/x.md", "public"), ("Knowledge/Internal/x.md", "internal"),
                           ("Knowledge/Personal/x.md", "private"), ("Knowledge/Reports/r.md", unmarked),
                           ("Knowledge", unmarked), ("Outputs/x", unmarked),
                           ("Knowledge/Library/../Reports/r.md", "private")):
            assert cl.of_path(ws, rel) == level, rel
        (b / ".project.json").write_text("{not json")
        assert cl.of_project(ws, "Lib") == "internal"


@pytest.mark.parametrize("bindings", [INTERNAL, "bindings: [\n"])
def test_what_holds_a_project_up_wins_over_its_field(ws, bindings):
    b = _level(_brain(ws), "public")
    assert cl.of_project(ws, "Lib") == "public"
    (b / "bindings.yaml").write_text(bindings)
    assert cl.of_project(ws, "Lib") == "internal"
    _level(b, "private")
    assert cl.of_project(ws, "Lib") == "private"


# ── the ways out ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("level,goes", [(None, False), ("internal", False), ("private", False), ("public", True)])
def test_with_the_switch_on_only_a_public_project_reaches_a_cloud_machine(ws, monkeypatch, level, goes):
    _level(_brain(ws), level)
    cl.set_public_only(True)
    sent = _push_recorder(monkeypatch)
    spec = _build(ws, "Lib", "fix it", "tests pass")
    assert _placed(spec["private"]) == ({"mine", "ec2-one", "elastic"} if goes else {"mine"})
    files = bs.collect(ws / "Projects" / "Lib", False)
    frozen = (bs.pack(files), bs.content_digest(files), len(files))
    for inst in (EC2, ELASTIC):
        for package in (None, frozen):
            if goes:
                asyncio.run(host.sync(inst, "Lib", ws, package=package))
                continue
            with pytest.raises(host.SyncRefused, match="nothing was sent"):
                asyncio.run(host.sync(inst, "Lib", ws, package=package))
    assert bool(sent) is goes
    asyncio.run(host.sync(_ssh(), "Lib", ws))                      # the person's own takes every level
    assert sent[-1] == "/api/hive/brains/Lib"
    row = host._row(host.local_brain(ws, "Lib"), None, True, refused=host.refusal(ws, "Lib", EC2))
    assert row["syncable"] is goes


@pytest.mark.parametrize("named,level", [("Knowledge/Reports/r.md", "internal"), ("Knowledge/Internal/i.md", "internal"),
                                         ("Projects/In/deliverables/m.html", "internal")])
def test_a_named_file_above_public_goes_only_to_the_persons_machine(ws, monkeypatch, named, level):
    _level(_brain(ws), "public")
    _write(ws, "Knowledge/Reports/r.md", "Knowledge/Internal/i.md", "Projects/In/deliverables/m.html",
           "Knowledge/Library/deliverables/ok.html")
    text = f"read `{named}` and `Knowledge/Library/deliverables/ok.html`"
    row = {"project_agent": {"brain": "Lib"}}
    root = ws / "Projects" / "Lib"
    # off: nothing is held, as before the levels
    assert _build(ws, "Lib", text, "ok")["private"] == []
    asyncio.run(so._internal_stays_home(EC2, row, text))
    assert named in tf.select(text, ws, root, inst=EC2)[0]

    cl.set_public_only(True)
    (why,) = _build(ws, "Lib", text, "ok")["private"]
    assert f"which is {level}" in why and _placed([why]) == {"mine"}
    assert _build(ws, "Lib", "x", f"like {named}")["private"]      # named in the acceptance
    for inst in ({}, EC2, ELASTIC):
        with pytest.raises(so.SwarmOutError, match=f"which is {level}"):
            asyncio.run(so._internal_stays_home(inst, row, text))
        with pytest.raises(so.SwarmOutError):                      # sent with an earlier round
            asyncio.run(so._internal_stays_home(inst, {**row, "task_files": {"sent": [named]}}, "go on"))
        files, left = tf.select(text, ws, root, inst=inst)
        assert files == ["Knowledge/Library/deliverables/ok.html"] and level in dict(left)[named]
    asyncio.run(so._internal_stays_home(_ssh(), row, text))
    assert named in tf.select(text, ws, root, inst=_ssh())[0]


def test_a_folder_that_holds_the_whole_brain_keeps_nothing_home(ws):
    """``select`` sends nothing for it, so it is no reason either."""
    _write(ws, "Knowledge/Reports/r.md")
    cl.set_public_only(True)
    assert _build(ws, "General", "tidy what `Knowledge/` says", "done", returns="answer")["private"] == []
    assert _build(ws, "General", "tidy `Knowledge/Reports/`", "done", returns="answer")["private"]


def test_a_folder_that_holds_more_than_public_is_said_to_be_left_in_part(ws):
    _level(_brain(ws), "public")
    _write(ws, "Knowledge/Library/a.md", "Knowledge/Reports/r.md")
    cl.set_public_only(True)
    files, left = tf.select("see `Knowledge/`", ws, ws / "Projects" / "Lib", inst=EC2)
    assert [f for f in files if f.endswith(".md")] == ["Knowledge/Library/a.md"] and left[0][0] == "Knowledge"


def test_the_package_of_named_files_is_made_for_its_machine(ws, monkeypatch):
    """What is really put on the wire, through ``send``."""
    import httpx
    _level(_brain(ws), "public")
    _write(ws, "Knowledge/Reports/r.html")
    cl.set_public_only(True)
    sent: list[bytes] = []

    async def go(inst):
        def take(request):
            sent.append(request.content)
            return httpx.Response(200, json={})
        async with httpx.AsyncClient(transport=httpx.MockTransport(take), base_url="http://hive") as c:
            return await tf.send(c, "so_0123456789ab", "read Knowledge/Reports/r.html", "Lib", inst=inst)
    said, row = asyncio.run(go(EC2))
    assert not sent and row == {"sent": [], "left": ["Knowledge/Reports/r.html"]} and "is internal" in said
    assert asyncio.run(go(_ssh()))[1]["sent"] == ["Knowledge/Reports/r.html"] and len(sent) == 1


def test_a_checkout_of_a_project_above_public_is_run_only_on_the_persons_machine(ws, tmp_path, monkeypatch):
    from core import swarm_exec
    from tests._exec_pair import git
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    repo = tmp_path / "lib"
    repo.mkdir()
    git(repo, "init", "-q")
    url = "https://github.com/acme/lib.git"                        # what Lib binds
    b = _level(_brain(ws), None)
    assert swarm_exec._private(repo, url) == ()
    cl.set_public_only(True)
    assert swarm_exec._private(repo, url) == ("it belongs to Lib, which is internal",)
    _level(b, "public")
    assert swarm_exec._private(repo, url) == ()


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("brain,at", [("Lib", "Projects/Lib"), ("General", "Knowledge/Library")])
def test_a_brain_with_an_old_list_goes_only_to_the_persons_machine(ws, monkeypatch, on, brain, at):
    _level(_brain(ws), "public")
    _write(ws, "Knowledge/Library/a.md", f"{at}/deliverables/kept.html")
    (ws / at / ".hive-ignore").write_bytes(b"\xff\xfe")            # read by nobody any more
    cl.set_public_only(on)
    sent = _push_recorder(monkeypatch)
    for inst in (EC2, ELASTIC):
        with pytest.raises(host.SyncRefused, match="move what it lists to Knowledge/Internal or Knowledge/Personal, "
                                                   "then delete the file"):
            asyncio.run(host.sync(inst, brain, ws))
    assert sent == []
    returns = {"returns": "answer"} if brain == "General" else {}
    assert _placed(_build(ws, brain, "do it", "done", **returns)["private"]) == {"mine"}
    other = "Lib" if brain == "General" else "General"
    returns = {"returns": "answer"} if other == "General" else {}
    assert _placed(_build(ws, other, f"see {at}/deliverables/kept.html", "done", **returns)["private"]) == {"mine"}
    asyncio.run(host.sync(_ssh(), brain, ws))
    (ws / at / ".hive-ignore").unlink()
    asyncio.run(host.sync(EC2, brain, ws))
    assert len(sent) == 2


@pytest.mark.parametrize("on", [False, True])
def test_what_is_private_never_goes_to_a_cloud_machine(ws, monkeypatch, on):
    _level(_brain(ws), "private")
    _level(_brain(ws, "Pub"), "public")
    _write(ws, "Knowledge/Personal/p.md", "Projects/Lib/deliverables/d.html")
    cl.set_public_only(on)
    sent = _push_recorder(monkeypatch)
    assert _placed(_build(ws, "Lib", "do it", "done")["private"]) == {"mine"}
    for named in ("Knowledge/Personal/p.md", "Projects/Lib/deliverables/d.html"):
        assert _placed(_build(ws, "Pub", f"read `{named}`", "done")["private"]) == {"mine"}
    for inst in (EC2, ELASTIC):
        with pytest.raises(host.SyncRefused, match="only to your own machine"):
            asyncio.run(host.sync(inst, "Lib", ws))
        assert tf.select("read `Knowledge/Personal/p.md`", ws, ws / "Projects" / "Pub", inst=inst)[0] == []
    assert sent == []
    asyncio.run(host.sync(_ssh(), "Lib", ws))
    assert len(sent) == 1


def test_the_general_brain_takes_its_internal_part_only_where_that_may_go(ws, tmp_path):
    _write(ws, "Knowledge/Library/a.md", "Knowledge/Internal/i.md", "Knowledge/Personal/p.md")
    inside = f"{bs.INTERNAL_PART}/i.md"

    def files(inst):
        got = bs.collect(ws / "Knowledge" / "Library", True, host.with_internal(True, inst))
        return {f for f in got if f.endswith(".md")}
    assert files(EC2) == files(ELASTIC) == {"a.md", inside}
    # the person's own machine holds Knowledge/Internal itself; a Swarm Run's freeze goes anywhere
    assert files(_ssh()) == files(None) == {"a.md"}
    full = bs.collect(ws / "Knowledge" / "Library", True, True)
    bs.install(tmp_path / "hive", "General", full, bs.content_digest(full))
    assert (tmp_path / "hive" / "Knowledge" / "Library" / inside).is_file()
    cl.set_public_only(True)
    assert files(EC2) == files(ELASTIC) == {"a.md"}
    less = bs.collect(ws / "Knowledge" / "Library", True, False)
    bs.install(tmp_path / "hive", "General", less, bs.content_digest(less))    # the next sync takes it back
    assert not (tmp_path / "hive" / "Knowledge" / "Library" / inside).exists()


def test_a_project_that_is_not_public_is_not_packaged_for_the_outside(ws, tmp_path):
    from core import ddd_packager as dp
    b = _level(_brain(ws), "internal")
    with pytest.raises(dp.PackagingError, match="Lib is internal"):
        dp.package_ddd(b, tmp_path / "out", external=True, targets=["open-plugin"])
    with pytest.raises(dp.PackagingError, match="Lib is internal"):
        dp.package_ddd(b, tmp_path / "out", publish=True, targets=["open-plugin"])
    assert not (tmp_path / "out").exists()


# ── who may change what ──────────────────────────────────────────────────────

@pytest.fixture
def app(ws, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import ddd_brain, hive
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(ddd_brain, "_workspace_root", lambda: ws)
    a = FastAPI()
    holder = with_caller(a, PERSON)
    a.include_router(ddd_brain.router, prefix="/api/ddd")
    a.include_router(hive.router, prefix="/api/hive")
    return TestClient(a), holder


def test_anyone_raises_a_level_and_only_the_person_lowers_one(ws, app):
    client, who = app
    b = _level(_brain(ws), None)

    def put(level, caller):
        who["caller"] = caller
        return client.put("/api/ddd/brains/Lib/level", json={"level": level}).status_code
    # no level written: for anyone else it counts as internal also while the switch is off,
    # so none can be marked public ahead of the day it is turned on
    for caller in NOT_PERSON:
        assert put("public", caller) == 403 and "level" not in json.loads((b / ".project.json").read_text())
    assert put("internal", AGENT) == 200 and put("private", AGENT) == 200
    assert put("internal", AGENT) == 403 and put("public", AGENT) == 403
    assert cl.of_project(ws, "Lib") == "private"
    assert put("public", PERSON) == 200 and cl.of_project(ws, "Lib") == "public"
    meta = json.loads((b / ".project.json").read_text())
    assert meta["name"] == "Lib" and meta["update_history"][-1]["source"] == "user"
    assert put("secret", PERSON) == 422
    # held up: not even the person sets it lower, and the page says why
    (b / "bindings.yaml").write_text(INTERNAL)
    r = client.put("/api/ddd/brains/Lib/level", json={"level": "public"})
    assert r.status_code == 409 and "svc is an internal repository" in r.json()["detail"]
    shown = client.get("/api/ddd/brains/Lib").json()["level"]
    # its documents still go while the switch is off (its tasks do not): never said to stay
    assert shown == {"level": "internal", "written": True, "floor": [{"kind": "repository", "name": "svc"}],
                     "cloud": True, "oldList": False, "switch": False}
    assert host.refusal(ws, "Lib", EC2) is None and ts.private_needs(b, {"skills": []})
    cl.set_public_only(True)
    shown = client.get("/api/ddd/brains/Lib").json()["level"]
    assert (shown["cloud"], shown["switch"]) == (False, True) and host.refusal(ws, "Lib", EC2)


def test_the_page_tells_a_level_nobody_chose_from_one_marked_public(ws):
    b = _level(_brain(ws), None)
    assert (cl.view(ws, "Lib")["level"], cl.view(ws, "Lib")["written"]) == ("public", False)
    _level(b, "public")
    assert cl.view(ws, "Lib")["written"] is True


@pytest.mark.parametrize("on", [False, True])
def test_the_page_says_an_internal_skill_keeps_its_brain_home(ws, monkeypatch, on):
    from core import project_agent
    _level(_brain(ws), "public")
    monkeypatch.setattr(project_agent, "internal_skills", lambda d: [f"{PRIVATE_SKILL_PREFIX}x"])
    cl.set_public_only(on)
    assert cl.view(ws, "Lib")["cloud"] is False and host.refusal(ws, "Lib", EC2)


def test_the_file_that_holds_a_level_is_written_by_its_path_only_by_the_person(ws):
    from types import SimpleNamespace
    from core.caller_identity import NotThePerson
    from routers.workspace_api import write_actor
    at = ws / "Projects" / "Lib"

    def by(who, *paths):
        return write_actor(SimpleNamespace(state=SimpleNamespace(caller=who)), *paths)
    with pytest.raises(NotThePerson):
        by(AGENT, at / "x.json", at / ".project.json")             # the target of a rename too
    by(AGENT, at / "x.json", at / "deliverables" / ".project.json")
    assert by(PERSON, at / ".project.json") == "user"


def test_only_the_person_changes_the_switch(app, cfg):
    client, who = app
    for caller in NOT_PERSON:
        who["caller"] = caller
        assert client.put("/api/hive/cloud-public-only", json={"on": True}).status_code == 403
        assert cl.public_only() is False
    who["caller"] = PERSON
    assert client.put("/api/hive/cloud-public-only", json={"on": True}).status_code == 200 and cl.public_only()
    from routers.settings import WRITABLE_KEYS
    assert cl.SETTING not in WRITABLE_KEYS                         # nor through the general settings route
    from core import human_settings
    row = human_settings._cloud_row()
    assert row["value"] is True and row["change"]["path"] == "/api/hive/cloud-public-only"


# ── general knowledge ────────────────────────────────────────────────────────

LIB, INT = "Knowledge/Library", "Knowledge/Internal"


@pytest.fixture
def told(monkeypatch):
    from core.ingestion import pipeline_v2, user_check
    from tests.test_cdf_refactor import SAID
    monkeypatch.setattr(user_check, "says", lambda claim, texts: user_check.Verdict(True, "said"))
    monkeypatch.setattr(user_check, "grounds", lambda claim, texts: user_check.Verdict(True, "said"))
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: [SAID])


def _judge(root: Path, **over):
    from core.ingestion.pipeline_v2 import run_unit_v2
    from tests.test_cdf_refactor import _cog, _row
    return run_unit_v2(_row(_cog(scope="project:Lathe care", topic="lesson", **over)), root)


def _entry(root: Path, folder: str, text: str, cand: str) -> str:
    """One CDF entry of the subject's document in *folder*; its ``<id> | <first line>``."""
    from core.ingestion import relations_v2
    f = root / folder / "lathe-care.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# Lathe care\n\n## What Worked\n\n{text} <!-- cand:cand-{cand}.unit -->\n\n## What Failed\n")
    (e,) = [e for e in relations_v2.pool(root, None) if e.path == f"{folder}/lathe-care.md"]
    return e.shown()


def test_nothing_the_ingestion_files_lands_in_the_library(tmp_path, told):
    """Every reference kind and every general subject, whatever the switch says; an addition to
    an entry of the Library too."""
    from typing import get_args
    from core.ingestion import contracts_v2 as c, pipeline_v2 as p
    from tests.test_cdf_refactor import _cog, _ws
    root = _ws(tmp_path)
    in_library = _entry(root, LIB, "- [guideline] **Oil the lathe spindle** before each long run.", "a")
    spec = c.SOURCE_UNIT.validate_python({"kind": "reference", "reference_kind": "spec", "title": "A standard",
                                          "summary": "What it says.", "body": "What it says.", "evidence": ["event:e1"]})
    kinds = get_args(type(spec).model_fields["reference_kind"].annotation)
    assert set(kinds) == set(c.REFERENCE_FOLDERS)
    for on in (False, True):
        cl.set_public_only(on)
        assert _judge(root).destination.relative_path == f"{INT}/lathe-care.md"
        d = _judge(root, adds=in_library)
        assert (d.reason, d.destination.relative_path) == ("adds", f"{INT}/lathe-care.md")
        went = [c.route_unit(spec.model_copy(update={"reference_kind": k, "source_url": "https://example.com/a"}),
                             None).relative_path for k in kinds]
        went += [c.route_general(c.SOURCE_UNIT.validate_python(_cog(topic="lesson")), subject).relative_path
                 for subject in (*p.GENERAL_SUBJECTS.values(), p.PERSON_SUBJECT, "Lathe care", None)]
        assert len(went) == len(kinds) + 5 and not [w for w in went if w.startswith(LIB)], on


@pytest.mark.parametrize("scope", ["user", "agent", "world"])
def test_a_public_project_does_not_collect_what_is_not_about_it(tmp_path, scope):
    from types import SimpleNamespace
    from core.ingestion import contracts_v2 as c, pipeline_v2 as p
    from tests.test_cdf_refactor import _cog
    unit, was = c.SOURCE_UNIT.validate_python(_cog(scope=scope, topic="lesson",
                                                      **({"user_kind": "profile"} if scope == "user" else {}))), SimpleNamespace(store="MEMORY")
    for cited in (False, True):
        assert p._home(unit, was, "Lib", None, cited_external=cited).relative_path.startswith(f"{INT}/")
        kept = p._home(unit, was, "Lib", None, cited_external=cited, internal=True)
        assert (kept.store, kept.project) == ("DDD", "Lib")         # an internal project keeps it


def test_a_moved_document_keeps_its_entries(cdf_env, monkeypatch):
    """Library to Internal through the workspace's rename route: an override declared by the
    entry, and a withdrawal by its old place, work at the new one, and nothing counts the
    entries as taken out by the person."""
    from core.ingestion import health, overrides, queries
    from core.ingestion.api import connect_rw
    from core.ingestion.entry_ids import removed_entries
    from core.ingestion.governed_edit import withdraw
    from tests.test_cdf_launch_explorer import PERSON_HTTP, api_ws
    from tests.test_cdf_provenance_at_source import _unit
    api, root = api_ws.__wrapped__(cdf_env, monkeypatch)
    old, new = f"{LIB}/lathe-care.md", f"{INT}/lathe-care.md"
    (root / INT).mkdir()
    (root / old).write_text("# Lathe care\n\n## What Worked\n\n## What Failed\n")

    def at(rel, cid, section="What Worked"):
        return f"{rel}#{section}#cand:{cid}.unit"
    conn = connect_rw()
    try:
        for cid in ("cand-a", "cand-b", "cand-c"):
            _unit(conn, cdf_env, cid, [], basis="inferred", rel=old, section="What Worked")
        # what replaces cand-a, decided while the document was in the Library
        _unit(conn, cdf_env, "cand-new", [], basis="inferred", vector={"overrides": [at(old, "cand-a")]})
        stay = at("Projects/P/2-understanding/PROJECT.md", "cand-new", "Recent Decisions")
        conn.execute("INSERT INTO ingestion_relations(subject_anchor,predicate,object_anchor,created,inactive) "
                     "VALUES (?,'derived_from',?,'2026-12-01',0)", (stay, at(old, "cand-c")))
        conn.commit()
        asyncio.run(api.rename_item(api.FolderRenameRequest(old_path=old, new_path=new), http=PERSON_HTTP))
        assert not (root / old).exists() and (root / new).read_text().count("<!-- cand:") == 3
        assert removed_entries(conn) == {}
        assert queries.item_detail("cand-c", root)["units"][0]["redaction_anchor"] == at(new, "cand-c")
        assert [r[0] for r in conn.execute("SELECT object_anchor FROM ingestion_relations WHERE inactive=0")] \
            == [at(new, "cand-c")] and health._dangling(conn, root)["status"] == "pass"
        assert overrides.apply(conn, "cand-new.unit") == 1
        withdraw(at(old, "cand-b"), "not so any more", actor="user", status="withdrawn")
        left = (root / new).read_text()
        assert "cand:cand-c.unit" in left and "cand:cand-a.unit" not in left and "cand:cand-b.unit" not in left
        assert {k: v["status"] for k, v in removed_entries(conn).items()} \
            == {"cand-a.unit": "overridden", "cand-b.unit": "withdrawn"}
    finally:
        conn.close()

@pytest.mark.parametrize("folder", [LIB, INT])
@pytest.mark.parametrize("on", [False, True])
def test_duplicates_and_overrides_are_looked_for_in_both_folders(tmp_path, told, folder, on):
    from core.brain_knowledge import brain_files
    from core.ingestion import relations_v2
    from core.ingestion.overrides import _global_refusal
    from core.ingestion.pipeline_v2 import _statement_home
    from tests.test_cdf_refactor import _ws
    root = _ws(tmp_path)
    ref = _entry(root, folder, "- [guideline] **Verify state** Verify current state before editing.", "a")
    cl.set_public_only(on)
    again = _judge(root)                                           # the same text, not declared
    assert again.decision == "reinforce"
    (entry,) = [e for e in relations_v2.pool(root, None) if e.shown() == ref]
    new = _judge(root, title="Another", what="Something else about the lathe altogether.").destination
    assert _global_refusal("general", entry, store=new.store, path=new.relative_path, basis="inferred") is None
    assert _global_refusal("general", entry, store=new.store, path=f"{LIB}/other.md", basis="user")
    assert _statement_home(new, entry).store == "COMMON_DDD"
    assert root / folder / "lathe-care.md" in brain_files(root, "General")
    assert root / folder / "lathe-care.md" in relations_v2.general_brain_files(root)


def test_the_new_folders_are_searched_and_kept_safe(tmp_path, monkeypatch):
    from core import store_backup, vec_db
    from core.data_safety import StoreClass, classify_store
    from core.ingestion import materializer
    from core.knowledge_store import KnowledgeStore, sync_knowledge_index
    from core.swarm_workspace_manager import KNOWLEDGE_SUBDIRS
    monkeypatch.setattr(materializer, "get_swarmws", lambda: tmp_path)
    monkeypatch.setattr(vec_db, "_DEFAULT_DB_PATH", tmp_path / "k.db")
    for name in ("Internal", "Personal"):
        (tmp_path / "Knowledge" / name).mkdir(parents=True)
        (tmp_path / "Knowledge" / name / "n.md").write_text(f"# {name}\n\n## Wombats\n\nA wombat of {name} digs.\n")
        assert name in KNOWLEDGE_SUBDIRS and f"Knowledge/{name}" in store_backup.SOURCES
        assert classify_store(tmp_path / "Knowledge" / name / "x.tmp") is StoreClass.IRREPLACEABLE
    assert materializer.is_governed(tmp_path / "Knowledge/Internal/n.md")
    with vec_db.open_vec_db() as conn:
        store = KnowledgeStore(conn)
        store.ensure_tables()
        sync_knowledge_index(store, tmp_path / "Knowledge")
        found = {r[0] for r in conn.execute("SELECT source_file FROM knowledge_chunks WHERE id IN "
                                            "(SELECT rowid FROM knowledge_fts WHERE knowledge_fts MATCH 'wombat')")}
    assert found == {"Internal/n.md", "Personal/n.md"}
