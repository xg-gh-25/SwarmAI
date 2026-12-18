"""A bound repository's commit is own work when the person or Swarm made it (S4).

Questions:
- the decision (``commit_origin.decide``), on a real git repository: a commit authored by
  the repository's configured ``user.email`` is own; one carrying the product's
  attribution identity (``SWARM_ATTRIBUTION``, as its author or a ``Co-Authored-By``
  trailer) is own only when it also names a Hive dispatch this machine logged: that
  identity is every SwarmAI user's, so alone (a teammate's SwarmAI commit, one fetched
  from elsewhere) it is unknown; another email's is unknown; a repository that cannot be
  read decides nothing; the identity is read from the one constant, never a copy;
- S4 records it when it registers the commit root, in the side table, leaving the
  immutable ``evidence_roots`` row as it was;
- the read (``provenance.lineage_origin`` / ``pipeline_v2._resolved``) answers own only from
  a recorded ``own`` row (no row, or ``unknown``: unknown) and starts no subprocess;
- the backfill: a dry run writes nothing, one pass fills the rows, a second does nothing, a
  repository that cannot be read gets no row, a git call that fails in a checkout is tried
  again at the next passes, ``MAX_TRIES`` times in all;
- what the earlier rule finalised is judged once more: a basis final ``external`` for
  unknown origin whose commit is now own is lowered to ``inferred`` once (a third-party one
  and a teammate's commit stay, ``user`` is untouched); an override refusal
  ``origin_unknown`` replayed under the earlier rule is judged again, a ``third_party`` one
  is not; a lesson left in a project for its origin moves; the backlog, done under the
  earlier rule, takes a new backup and runs again, then is done.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

from tests.test_cdf_override_origin import _ANCHOR, _cognition, _ddd, _ref
from tests.test_cdf_provenance_at_source import _lesson, _row, _state, _unit
from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401  (fixture)

PERSON = "person@example.com"
TEAMMATE = "teammate@example.com"
SWARM_TRAILER = "Co-Authored-By: Swarm <swarm@swarmai.dev>"
DISPATCH = "so_0123456789ab"          # a dispatch this machine logged (the fixture's log)
FOREIGN = "so_ba9876543210"           # one it did not


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch) -> tuple[Path, dict[str, str]]:
    """A git repository configured with the person's identity, this machine's dispatch log
    naming DISPATCH, and {name: sha} of its commits: the person's; a teammate's with Swarm's
    trailer; one authored by Swarm with no dispatch; the person's Hive work (authored by
    Swarm, naming DISPATCH); someone else's Hive work (naming FOREIGN); a teammate's."""
    from core import swarm_out
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [{"dispatch_id": DISPATCH}])
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", PERSON)
    _git(path, "config", "user.name", "Person")
    _git(path, "config", "commit.gpgsign", "false")
    shas = {}
    for name, author, trailer in (("person", None, None),
                                  ("with_swarm", f"Teammate <{TEAMMATE}>", SWARM_TRAILER),
                                  ("swarm", "Swarm <SWARM@swarmai.dev>", None),
                                  ("hive", "Swarm <swarm@swarmai.dev>", f"Hive-Dispatch: {DISPATCH}"),
                                  ("hive_foreign", "Swarm <swarm@swarmai.dev>",
                                   f"Hive-Dispatch: {FOREIGN}\n{SWARM_TRAILER}"),
                                  ("teammate", f"Teammate <{TEAMMATE}>", None)):
        args = ["commit", "-q", "--allow-empty", "-m", f"{name}\n\n{trailer}" if trailer else name]
        if author:
            args.append(f"--author={author}")
        _git(path, *args)
        shas[name] = _git(path, "rev-parse", "HEAD")
    return path, shas


def _root(repository: Path | str, sha: str, record: str | None = None) -> str:
    from core.ingestion import api_v2
    return api_v2.register_root("commit", f"repo:{repository}:{sha}", record or f"record {sha}",
                                "external")


def _origins() -> dict[str, tuple[str, str]]:
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='commit_origin'").fetchone() is None:
            return {}
        return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT root_id, origin, reason FROM commit_origin")}
    finally:
        conn.close()


# 1 ── the decision, from the commit itself

def test_whose_commit_it_is_is_decided_from_the_commit(repo, tmp_path):
    from core.ingestion import commit_origin
    path, shas = repo
    missing = "0" * 40
    decided = commit_origin.decide(path, [*shas.values(), missing])
    assert decided == {
        shas["person"]: ("own", commit_origin.CONFIGURED_IDENTITY),
        # Swarm's identity is every SwarmAI user's: alone it says whose the commit is not
        shas["with_swarm"]: ("unknown", commit_origin.ATTRIBUTION_ONLY),
        shas["swarm"]: ("unknown", commit_origin.ATTRIBUTION_ONLY),
        shas["hive"]: ("own", commit_origin.OWN_DISPATCH),
        shas["hive_foreign"]: ("unknown", commit_origin.ATTRIBUTION_ONLY),
        shas["teammate"]: ("unknown", commit_origin.OTHER_AUTHOR),
    }                                           # a commit git does not know: no answer
    # a repository that cannot be read decides nothing
    (tmp_path / "plain").mkdir()
    assert commit_origin.decide(tmp_path / "plain", [shas["person"]]) is None
    assert commit_origin.decide(tmp_path / "gone", [shas["person"]]) is None


def test_the_attribution_identity_is_read_from_the_one_constant(repo, monkeypatch):
    from core import prompt_builder
    from core.ingestion import commit_origin
    path, shas = repo
    monkeypatch.setitem(prompt_builder.SWARM_ATTRIBUTION, "commit", "Co-Authored-By: Bot <bot@example.org>")
    decided = commit_origin.decide(path, [shas["hive"], shas["person"]])
    assert decided[shas["hive"]] == ("unknown", commit_origin.OTHER_AUTHOR)
    assert decided[shas["person"]][0] == "own"


def test_a_commit_fetched_from_elsewhere_with_swarms_trailer_stays_unknown(repo, tmp_path):
    """Another SwarmAI user's commit (or one anyone wrote the trailer into), fetched into
    the bound repository: no dispatch of this machine names it."""
    from core.ingestion import commit_origin
    path, _shas = repo
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.email", TEAMMATE)
    _git(other, "config", "user.name", "Teammate")
    _git(other, "commit", "-q", "--allow-empty", "-m", f"theirs\n\n{SWARM_TRAILER}\nHive-Dispatch: {FOREIGN}")
    _git(path, "fetch", "-q", str(other), "HEAD")
    sha = _git(path, "rev-parse", "FETCH_HEAD")
    assert commit_origin.decide(path, [sha]) == {sha: ("unknown", commit_origin.ATTRIBUTION_ONLY)}


def test_another_configured_identity_makes_the_persons_commit_someone_elses(repo):
    from core.ingestion import commit_origin
    path, shas = repo
    _git(path, "config", "user.email", "someone@example.com")
    assert commit_origin.decide(path, [shas["person"]])[shas["person"]][0] == "unknown"


# 2 ── S4 records it at registration; the read answers from the record only

class _NoUnits:
    def extract(self, prompt):
        from types import SimpleNamespace
        return SimpleNamespace(value=[], raw="[]")


def test_s4_records_the_origin_when_it_registers_the_commit(cdf_env, repo):
    from core.ingestion.api import connect_rw
    from core.ingestion.provenance import lineage_origin
    from core.ingestion.sources import s4_code
    from core.ingestion.store import connect_ro
    connect_rw().close()
    path, shas = repo
    rows = [{"sha": sha, "repository": str(path), "record": f"record of {name}"}
            for name, sha in shas.items()]
    s4_code.extract_commits(rows, run_landed_commits=set(), covered_commits={}, project_hint="P",
                            llm=_NoUnits())
    # the same roots, registered again
    roots = {name: _root(path, sha, f"record of {name}") for name, sha in shas.items()}
    origins = _origins()
    expect = {"person": "own", "with_swarm": "unknown", "swarm": "unknown", "hive": "own",
              "hive_foreign": "unknown", "teammate": "unknown"}
    assert {name: origins[r][0] for name, r in roots.items()} == expect
    assert {name: lineage_origin([r]) for name, r in roots.items()} == expect
    conn = connect_ro()
    try:                                   # the immutable root is as S4 always registered it
        trusts = {r[0] for r in conn.execute("SELECT trust FROM evidence_roots WHERE root_kind='commit'")}
    finally:
        conn.close()
    assert trusts == {"external"}


def test_a_repository_s4_cannot_read_records_nothing(cdf_env, tmp_path):
    from core.ingestion.api import connect_rw
    from core.ingestion.provenance import lineage_origin
    from core.ingestion.sources import s4_code
    connect_rw().close()
    sha = "a" * 40
    s4_code.extract_commits([{"sha": sha, "repository": str(tmp_path / "gone"), "record": "x"}],
                            run_landed_commits=set(), covered_commits={}, llm=_NoUnits())
    assert _origins() == {}
    assert lineage_origin([_root(tmp_path / "gone", sha, "x")]) == "unknown"


def test_the_read_answers_own_only_from_a_recorded_row_and_runs_no_git(cdf_env, repo, monkeypatch):
    from core.ingestion import commit_origin
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import _resolved
    from core.ingestion.provenance import lineage_origin
    connect_rw().close()
    path, shas = repo
    person, teammate = _root(path, shas["person"]), _root(path, shas["teammate"])
    assert lineage_origin([person]) == "unknown"          # no row (no table yet): unknown

    conn = connect_rw()
    try:
        commit_origin.ensure_table(conn)
        conn.execute("INSERT INTO commit_origin(root_id,origin,reason,at) VALUES (?,?,?,?)",
                     (person, "own", "configured_identity", "t"))
        conn.execute("INSERT INTO commit_origin(root_id,origin,reason,at) VALUES (?,?,?,?)",
                     (teammate, "unknown", "other_author", "t"))
        conn.commit()
    finally:
        conn.close()

    def no_process(*a, **k):
        raise AssertionError("the read path started a process")
    for name in ("run", "Popen", "check_output", "call"):
        monkeypatch.setattr(subprocess, name, no_process)
    assert lineage_origin([person]) == "own"
    assert lineage_origin([teammate]) == "unknown"
    assert lineage_origin([person, teammate]) == "unknown"
    resolved = _resolved(_row(_lesson(), [person]))
    assert resolved.cited_origin == "own" and resolved.cited_external is False
    assert _resolved(_row(_lesson(), [teammate])).cited_external is True


# 3 ── the backfill: once, a dry run first

def test_the_backfill_dry_run_writes_nothing_one_pass_fills_and_a_second_does_nothing(cdf_env, repo, tmp_path):
    from core.ingestion import commit_origin
    from core.ingestion.api import connect_rw
    from core.ingestion.store import connect_ro
    connect_rw().close()
    path, shas = repo
    roots = {name: _root(path, sha) for name, sha in shas.items()}
    gone = _root(tmp_path / "gone", "b" * 40)

    before = _state(cdf_env)
    conn = connect_ro()
    try:
        dry = commit_origin.backfill(conn, dry_run=True)
    finally:
        conn.close()
    assert _state(cdf_env) == before and _origins() == {}
    assert (dry["judged"], dry["own"], dry["unknown"], dry["unread"]) == (7, 2, 4, 1)

    conn = connect_rw()
    try:
        first = commit_origin.backfill(conn)
        second = commit_origin.backfill(conn)
        past = commit_origin.backfill(conn, after=first["after"])
    finally:
        conn.close()
    origins = _origins()
    assert {name: origins[r][0] for name, r in roots.items()} == {
        "person": "own", "with_swarm": "unknown", "swarm": "unknown", "hive": "own",
        "hive_foreign": "unknown", "teammate": "unknown"}
    assert gone not in origins                                 # a repository missing: no row
    assert first["origins"] == {r: o for r, (o, _why) in origins.items()}
    assert second["own"] == second["unknown"] == 0             # nothing recorded twice
    assert past["judged"] == 0                                 # nothing left past the cursor


def test_a_git_call_that_fails_in_a_checkout_is_tried_again_then_given_up(cdf_env, repo, monkeypatch):
    from core.ingestion import commit_origin
    from core.ingestion.api import connect_rw
    from core.ingestion.sources import commit_coverage
    connect_rw().close()
    path, shas = repo
    root = _root(path, shas["person"])
    real = commit_coverage._git
    broken = {"on": True}
    monkeypatch.setattr(commit_coverage, "_git",
                        lambda *a, **k: None if broken["on"] else real(*a, **k))   # a timeout
    conn = connect_rw()
    try:
        first = commit_origin.backfill(conn)
        assert first["retry"] == {root: 1} and _origins() == {}
        second = commit_origin.backfill(conn, after=first["after"], retry=first["retry"])
        assert second["retry"] == {root: 2} and second["judged"] == 1
        broken["on"] = False                                        # it reads again
        third = commit_origin.backfill(conn, after=second["after"], retry=second["retry"])
        assert third["retry"] == {} and _origins()[root][0] == "own"
        # failing every time, a root is given up after MAX_TRIES passes
        other = _root(path, shas["teammate"])
        broken["on"] = True
        state = {"after": "", "retry": {}}          # a fresh pass: the cursor orders root ids
        passes = 0
        while True:
            state = commit_origin.backfill(conn, after=state["after"], retry=state["retry"])
            if not state["judged"]:
                break
            passes += 1
        assert passes == commit_origin.MAX_TRIES and other not in _origins()
    finally:
        conn.close()


# 4 ── what the earlier rule finalised is judged once more

# the tables as the earlier rule made them: no rule column
_OLD_REDERIVE = """CREATE TABLE basis_rederive (unit_id TEXT PRIMARY KEY, before TEXT NOT NULL,
  after TEXT NOT NULL CHECK (after IN ('inferred','external')), reason TEXT NOT NULL,
  tries INTEGER NOT NULL, final INTEGER NOT NULL, rendered TEXT, at TEXT NOT NULL,
  render_tries INTEGER NOT NULL DEFAULT 0)"""
_OLD_REHOME = """CREATE TABLE unit_rehome (unit_id TEXT PRIMARY KEY, from_path TEXT NOT NULL,
  from_anchor TEXT, to_path TEXT, state TEXT NOT NULL CHECK (state IN ('writing','moved','left')),
  reason TEXT NOT NULL, at TEXT NOT NULL)"""
_OLD_BACKLOG = """CREATE TABLE provenance_backlog (step TEXT PRIMARY KEY,
  state TEXT NOT NULL CHECK (state IN ('running','done')), cutoff TEXT NOT NULL,
  runs INTEGER NOT NULL DEFAULT 0, detail TEXT, at TEXT NOT NULL)"""
_PROJECT = "Projects/P/2-understanding/PROJECT.md"
_IMPROVEMENT = "Projects/P/2-understanding/IMPROVEMENT.md"


@pytest.fixture
def earlier(cdf_env, repo, monkeypatch):
    """A store the earlier rule's backlog finished on: units citing the person's commit, a
    teammate's commit, a web page, the person's words; each external basis judged final
    under that rule, a provenance refusal replayed under it, a lesson left in P."""
    from core.ingestion import api_v2
    from core.ingestion.api import connect_rw
    from core.ingestion.untrusted_fence import _marker_path
    _marker_path().parent.mkdir(parents=True, exist_ok=True)
    _marker_path().write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr("core.ingestion.user_check.grounds",
                        lambda *a, **k: pytest.fail("the backlog asked a model"))
    _ddd(cdf_env)
    path, shas = repo
    person, teammate = _root(path, shas["person"]), _root(path, shas["teammate"])
    web = api_v2.register_root("web_document", "https://example.com/a", "page", "external")
    conn = connect_rw()
    try:
        _unit(conn, cdf_env, "cand-person", [person], basis="external", marked=True)
        _unit(conn, cdf_env, "cand-team", [teammate], basis="external", marked=True)
        _unit(conn, cdf_env, "cand-web", [web], basis="external", marked=True)
        _unit(conn, cdf_env, "cand-user", [person], basis="user")
        _unit(conn, cdf_env, "cand-unknown", [person], basis="inferred", payload=_cognition(_ref()),
              vector={"override_refused": [{"ref": _ref(), "reason": "origin_unknown"}],
                      "override_replayed": {"at": "t", "rule": "cited_origin", "replayed": "provenance"}})
        _unit(conn, cdf_env, "cand-third", [web], basis="inferred",
              payload=dict(_cognition(_ref()), title="A third-party claim about drafts"),
              vector={"override_refused": [{"ref": _ref(), "reason": "third_party"}],
                      "override_replayed": {"at": "t", "rule": "cited_origin", "replayed": "provenance"}})
        _unit(conn, cdf_env, "cand-lesson", [person], basis="external", rel=_IMPROVEMENT,
              section="What Worked", payload=_lesson(), rerouted_from="EVOLUTION")
        conn.execute(_OLD_REDERIVE)
        for cid, reason in (("cand-person", "origin_unknown"), ("cand-team", "origin_unknown"),
                            ("cand-web", "third_party"), ("cand-lesson", "origin_unknown")):
            conn.execute("INSERT INTO basis_rederive VALUES (?,?,?,?,3,1,NULL,'2026-12-10',0)",
                         (f"{cid}.unit", "external", "external", reason))
        conn.execute(_OLD_REHOME)
        conn.execute("INSERT INTO unit_rehome VALUES ('cand-lesson.unit',?,NULL,NULL,'left',"
                     "'basis_external','2026-12-10')", (_IMPROVEMENT,))
        conn.execute(_OLD_BACKLOG)
        for step in ("backup", "rederive", "replay", "rehome"):
            conn.execute("INSERT INTO provenance_backlog VALUES (?,'done','2026-12-05T00:00:00',1,'{}',"
                         "'2026-12-10')", (step,))
        conn.commit()
    finally:
        conn.close()
    return cdf_env


def _bases(conn) -> dict[str, str]:
    return dict(conn.execute("SELECT unit_id, basis FROM unit_basis"))


def test_a_basis_final_as_untold_under_the_earlier_rule_is_lowered_once_when_now_own(earlier):
    from core.ingestion import basis_rederive, commit_origin
    from core.ingestion.api import connect_rw
    from core.ingestion.provenance import ORIGIN_RULE
    conn = connect_rw()
    try:
        commit_origin.backfill(conn)
        first = basis_rederive.rederive(conn, earlier["workspace"])
        bases = _bases(conn)
        rows = {r[0]: r[1:] for r in conn.execute(
            "SELECT unit_id, after, reason, final, tries, rule FROM basis_rederive")}
        second = basis_rederive.rederive(conn, earlier["workspace"])
    finally:
        conn.close()
    judged = {u["unit_id"] for u in first["units"]}
    assert judged == {"cand-person.unit", "cand-team.unit", "cand-lesson.unit"}   # not the web one
    assert bases["cand-person.unit"] == "inferred" and bases["cand-lesson.unit"] == "inferred"
    assert bases["cand-team.unit"] == "external" and bases["cand-web.unit"] == "external"
    assert bases["cand-user.unit"] == "user"
    assert rows["cand-person.unit"] == ("inferred", "own_work", 1, 1, ORIGIN_RULE)
    assert rows["cand-team.unit"] == ("external", "origin_unknown", 0, 1, ORIGIN_RULE)  # tries afresh
    assert rows["cand-web.unit"][:3] == ("external", "third_party", 1)                   # untouched
    entry = next(ln for ln in (earlier["workspace"] / _PROJECT).read_text(encoding="utf-8").splitlines()
                 if "cand-person.unit" in ln)
    text = (earlier["workspace"] / _PROJECT).read_text(encoding="utf-8")
    assert "taint:external" not in text.split(entry, 1)[1].splitlines()[1]          # mark rendered away
    # once: the lowered unit is never judged again; the teammate's, still untold, is
    assert {u["unit_id"] for u in second["units"]} == {"cand-team.unit"}


def test_an_unknown_origin_refusal_replayed_under_the_earlier_rule_is_judged_again(earlier):
    from core.ingestion import commit_origin, override_replay
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    try:
        commit_origin.backfill(conn)
        plans = override_replay.replay(conn, earlier["workspace"])
        vector = json.loads(conn.execute("SELECT decision FROM ingestion_units WHERE unit_id='cand-unknown.unit'"
                                         ).fetchone()[0])["version_vector"]
        again = override_replay.replay(conn, earlier["workspace"])
    finally:
        conn.close()
    assert [p["unit_id"] for p in plans] == ["cand-unknown.unit"]      # not the third-party one
    assert vector["overrides"] == [_ANCHOR] and vector["override_replayed"]["rule"] == override_replay.RULE
    assert "live agent session" not in (earlier["workspace"] / _PROJECT).read_text(encoding="utf-8")
    assert again == []


def test_the_backlog_done_under_the_earlier_rule_runs_again_after_a_new_backup(earlier):
    from core.ingestion import provenance_backlog
    from core.ingestion.api import connect_rw
    from core.ingestion.overrides import in_force
    from core.ingestion.provenance import ORIGIN_RULE
    ws = earlier["workspace"]
    conn = connect_rw()
    try:
        passes = []
        for _ in range(10):
            passes.append(provenance_backlog.run(conn, ws))
            if passes[-1]["state"] == "done":
                break
        bases = _bases(conn)
        marks = {r[0]: r[1:] for r in conn.execute("SELECT step, state, rule, cutoff FROM provenance_backlog")}
        lesson = json.loads(conn.execute("SELECT destination FROM ingestion_units "
                                         "WHERE unit_id='cand-lesson.unit'").fetchone()[0])
    finally:
        conn.close()
    assert passes[-1] == {"state": "done", "steps": {}}
    assert passes[0]["steps"]["rederive"] == {"waiting": "commit_origin"}
    assert passes[0]["steps"]["replay"] == {"waiting": "commit_origin"}
    assert len(list((earlier["data"] / "backups" / "ingestion").glob("*.db"))) == 1   # its own backup
    assert {s: m[:2] for s, m in marks.items()} == {
        s: ("done", ORIGIN_RULE) for s in ("backup", *provenance_backlog.STEPS)}
    assert marks["backup"][2] > "2026-12-05"                            # a new cutoff
    assert bases["cand-person.unit"] == "inferred" and bases["cand-team.unit"] == "external"
    assert bases["cand-web.unit"] == "external" and bases["cand-user.unit"] == "user"
    # the lesson, left in P for its basis under the earlier rule, is now in the General Brain
    assert lesson["store"] == "COMMON_DDD"
    assert in_force(ws, _IMPROVEMENT, "cand:cand-lesson.unit") is False


def test_the_backlog_dry_run_reads_what_the_backfill_would_record_and_writes_nothing(earlier):
    from core.ingestion import provenance_backlog
    from core.ingestion.store import connect_ro
    before = _state(earlier)
    conn = connect_ro()
    try:
        plan = provenance_backlog.run(conn, earlier["workspace"], dry_run=True)
    finally:
        conn.close()
    assert plan["state"] == "dry_run"
    co = plan["steps"]["commit_origin"]
    assert (co["judged"], co["own"], co["unknown"], co["unread"]) == (2, 1, 1, 0)
    assert "_origins" not in co
    assert plan["steps"]["rederive"]["lowered"] == 2                   # the person's two units
    assert plan["steps"]["replay"]["retire"] == 1
    assert _state(earlier) == before
    assert not (earlier["data"] / "backups" / "ingestion").exists()


def test_a_rule_recorded_today_is_not_judged_again(earlier):
    """Marks of the rule in force are final: nothing reopens them."""
    from core.ingestion import provenance_backlog
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    try:
        for _ in range(10):
            if provenance_backlog.run(conn, earlier["workspace"])["state"] == "done":
                break
        conn.execute("UPDATE unit_basis SET basis='external' WHERE unit_id='cand-person.unit'")
        conn.commit()
        assert provenance_backlog.run(conn, earlier["workspace"]) == {"state": "done", "steps": {}}
        from core.ingestion import basis_rederive
        assert basis_rederive._due(conn, None) == []
    finally:
        conn.close()
