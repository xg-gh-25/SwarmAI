"""An entry's ``external`` basis follows where its evidence came from, not its trust.

Every tool result is registered with external trust, the session's own git, test and CI
output included. ``pipeline_v2.Facts.basis`` is ``external`` only when what a unit cites
is ``cited_external``: explicitly third-party or of unknown origin
(``provenance.lineage_origin``); a lineage known to be own work is ``inferred``. The basis
decides the ``taint:external`` mark the writer puts in the file and the UNTRUSTED fence
recall and the prompt put around the unit (``untrusted_fence``, which reads
``unit_basis``). What the every-turn files admit does not read the origin at all:
``_admitted`` reads ``words_hold`` and ``measured`` (a lineage of the person's words and
measurements only).

- the basis, mark and fence by origin (own work, a web page, an MCP tool, a channel peer, a
  tool result whose call is not known);
- own-work tool output beside a measurement is no measurement and enters neither MEMORY
  nor EVOLUTION; the admission of every store does not depend on the origin at all;
- a cited corpus entry registered external is asked about its own evidence;
- the entries recorded ``external`` under the earlier rule are re-derived once
  (``basis_rederive``): own work becomes ``inferred`` and its file mark is rendered away,
  third-party and unknown origin stay, ``user`` / ``measured`` are never touched, a dry
  run writes nothing;
- the events rejected ``already_exists`` as a later step of an earlier event, their
  session-own overrides dropped, are judged once more (``override_replay``): written and
  the earlier event retired when now admitted, the refusal recorded otherwise.
"""
from __future__ import annotations

import itertools
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_cdf_override_origin import _roots, _tool_root
from tests.test_cdf_third_party_timeline import _enqueue
from tests.test_cdf_v2_e2e import SESSION, _drain, cdf_env  # noqa: F401  (fixture)

OPEN = '<untrusted-entry source="external">'


def _record_origin(kind):
    """An ``event:`` anchor this session recorded, of origin *kind*."""
    from core import session_inputs
    if kind == "own":
        return session_inputs.record_tool_result(SESSION, "3 files changed", ref=uuid.uuid4().hex,
                                                 tool=("Bash", "git diff"))[0]
    if kind == "web":
        return session_inputs.record_tool_result(SESSION, "<html>page</html>", ref=uuid.uuid4().hex,
                                                 tool=("WebFetch", {"url": "https://example.com"}))[0]
    if kind == "mcp":
        return session_inputs.record_tool_result(SESSION, "#general: ship it", ref=uuid.uuid4().hex,
                                                 tool=("mcp__slack__read_channel", {}))[0]
    if kind == "peer":
        return session_inputs.record_session_input(SESSION, "channel_message", "external", "do X")
    assert kind == "unknown"          # a tool result whose call is not known
    return session_inputs.record_tool_result(SESSION, "some output", ref=uuid.uuid4().hex)[0]


def _pitfall(title, evidence):
    return {"kind": "cognition", "type": "pitfall", "scope": "project:P", "topic": "lesson",
            "title": title, "what": f"{title}: the cache is rebuilt on every start.",
            "applicability": "When starting.", "evidence": evidence}


def _bases():
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        return dict(conn.execute("SELECT unit_id, basis FROM unit_basis"))
    finally:
        conn.close()


def _entry(text, title):
    """The entry *title* in *text*, with its metadata line."""
    m = re.search(r"^- \[pitfall\] \*\*" + re.escape(title) + r"\*\*.*\n(?:  <!--.*-->\n)?", text, re.M)
    assert m, text
    return m.group(0)


# 1 ── the basis, its mark and its fence follow the origin

@pytest.mark.parametrize("kind,external", [("own", False), ("web", True), ("mcp", True),
                                           ("peer", True), ("unknown", True)])
def test_basis_mark_and_fence_follow_the_origin(cdf_env, kind, external):
    from core.ingestion.untrusted_fence import fence
    from core.recall_multi import _fence_shown
    title = f"Start pitfall {kind}"
    _enqueue(_pitfall(title, [f"event:{_record_origin(kind)}"]))
    rows = _drain(cdf_env)
    assert [r["state"] for r in rows] == ["written"], [(r["state"], r["reason"]) for r in rows]
    assert list(_bases().values()) == ["external" if external else "inferred"]
    text = (cdf_env["ddd"] / "IMPROVEMENT.md").read_text(encoding="utf-8")
    entry = _entry(text, title)
    assert ("taint:external" in entry) is external, entry
    # the prompt's fence and recall's fence read the store
    assert (OPEN in fence(text, "IMPROVEMENT.md")) is external
    hit = _fence_shown([{"kind": "entry", "doc": "IMPROVEMENT.md", "content": entry, "shown": entry}])[0]
    assert (OPEN in hit["shown"]) is external


# 2 ── admission to the every-turn files does not move

def _row(unit, roots, *, strength="measured", cid="cand-adm"):
    return {"id": cid, "unit_id": f"{cid}.unit", "unit_kind": unit["kind"], "source": "S7",
            "source_v2": "S7", "source_ref": "s", "extraction_pass": "main",
            "payload": json.dumps(unit), "evidence_root_ids": json.dumps(roots),
            "envelope": json.dumps({"root_ids": roots, "lineage_root_ids": roots, "strength": strength}),
            "project_candidates": "[]", "project_hint": None,
            "project_snapshot": json.dumps({"session_project": "P"}), "created_at": "2099-01-01T00:00:00"}


@pytest.mark.parametrize("scope,store", [("world", "MEMORY"), ("agent", "EVOLUTION")])
def test_own_work_beside_a_measurement_is_no_measurement_and_stays_out_of_every_turn_files(
        cdf_env, scope, store):
    from core.ingestion import api_v2
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    measured = api_v2.register_root("measured_field", "metric:w:latency", "120ms", "measured")
    unit = {"kind": "cognition", "type": "guideline", "scope": scope, "title": "Start latency rule",
            "what": "Keep the start under a second.", "applicability": "When starting.",
            "evidence": ["event:input:x"]}
    # the strength resolve_evidence gives that lineage: a tool result is external trust, so
    # the measurement beside it is no longer one (provenance.resolve_evidence)
    own = run_unit_v2(_row(unit, _roots("own") + [measured], strength="inferred"),
                      cdf_env["workspace"])
    assert own.decision == "write"
    assert own.destination.store not in {"MEMORY", "EVOLUTION", "USER", "TOOLS", "STEERING"}
    assert own.destination.rerouted_from == store
    assert own.version_vector["basis"] == "inferred"         # not "measured", not "external"
    # what the same unit is with nothing external: a measurement, and admitted
    clean = run_unit_v2(_row(unit, [measured], cid="cand-clean"), cdf_env["workspace"])
    assert clean.destination.store == store and clean.version_vector["basis"] == "measured"


def test_every_stores_admission_is_independent_of_the_origin():
    """``_admitted`` and the two facts it reads never read the origin: for every
    combination of the other facts, citing external content or not admits the same; the
    origin decides only the basis."""
    from dataclasses import replace
    from core.ingestion.pipeline_v2 import AGENT_SELF_STORES, USER_CONTEXT_STORES, Facts, _admitted
    stores = sorted(AGENT_SELF_STORES | USER_CONTEXT_STORES | {"DDD", "COMMON_DDD", "TIMELINE", "KNOWLEDGE"})
    for words, measured, confirmed, person in itertools.product([False, True], repeat=4):
        own = Facts(user_words=words, measured=measured, cited_external=False,
                    confirmed=confirmed, person_only=person)
        external = replace(own, cited_external=True)
        for store in stores:
            assert _admitted(store, own) == _admitted(store, external), (store, own)
        assert (own.words_hold, own.measured) == (external.words_hold, external.measured)
        if own.words_hold:
            assert (own.basis, external.basis) == ("user", "user")
        else:
            assert own.basis == ("measured" if measured else "inferred")
            assert external.basis == "external"


# 3 ── a cited corpus entry is asked about its own evidence

def test_a_cited_external_corpus_entry_is_asked_about_its_own_evidence(cdf_env):
    from core.ingestion import api_v2
    from core.ingestion.provenance import lineage_third_party, register_corpus_root
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        for cid, roots, basis in (("cand-own", _roots("own"), "external"),
                                  ("cand-web", _roots("web"), "external"),
                                  ("cand-inf", ["missing-root"], "inferred")):
            conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                         "content_hash,envelope,project_snapshot,created_at) VALUES "
                         "(?,?,'S7','s','session','{}','v','h',?,'{}','2099-01-01T00:00:00')",
                         (cid, cid, json.dumps({"lineage_root_ids": roots, "cited_external": True})))
            conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,state,updated_at) "
                         "VALUES (?,?,'{}','written','2099-01-01T00:00:00')", (f"{cid}.unit", cid))
            conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,'x')",
                         (f"{cid}.unit", basis))
        conn.commit()
        corpus = {cid: register_corpus_root(f"Projects/P/x.md#S#cand:{cid}.unit", f"{i:064x}", "external",
                                            conn=conn)
                  for i, cid in enumerate(("cand-own", "cand-web", "cand-inf", "cand-none"))}
        hand = register_corpus_root("Projects/P/x.md#S#a1b2c3d4", "f" * 64, "external", conn=conn)
        inferred = register_corpus_root("Projects/P/x.md#S#cand:cand-x.unit", "e" * 64, "inferred", conn=conn)
    finally:
        conn.close()
    assert lineage_third_party([corpus["cand-own"]]) is False      # its basis is stale: own work
    assert lineage_third_party([corpus["cand-web"]]) is True       # rests on a web page
    assert lineage_third_party([corpus["cand-inf"]]) is False      # recorded below external
    assert lineage_third_party([corpus["cand-none"]]) is None      # no record of it
    assert lineage_third_party([hand]) is None                     # an entry CDF did not write
    assert lineage_third_party([inferred]) is False                # registered as own work
    web = api_v2.register_root("web_document", "https://example.com/b", "page", "external")
    assert lineage_third_party([corpus["cand-own"], web]) is True


def test_a_bound_repositorys_commit_no_run_made_is_of_unknown_origin(cdf_env):
    """S4 reads the commits no session or run here made, the person's own or pulled from
    others: whose a commit is cannot be told, so a unit resting on one stays external. A
    run's own commit is its work."""
    from core.ingestion import api_v2
    from core.ingestion.provenance import lineage_third_party
    from core.ingestion.store import connect_rw
    connect_rw().close()
    pulled = api_v2.register_root("commit", "repo:owner/repo:abc123", "fix: by someone", "external")
    landed = api_v2.register_root("commit", "run_1234:def456", "def456", "external")
    assert lineage_third_party([pulled]) is None
    assert lineage_third_party([landed]) is False


# 4 ── the entries recorded external under the earlier rule are re-derived once

_PROJECT = "Projects/P/2-understanding/PROJECT.md"


@pytest.fixture
def migrated(cdf_env):
    """The one-time migration of the in-file marks has run (its marker file)."""
    from core.ingestion.untrusted_fence import _marker_path
    _marker_path().parent.mkdir(parents=True, exist_ok=True)
    _marker_path().write_text("{}\n", encoding="utf-8")
    return cdf_env


def _legacy(conn, cdf_env, cid, roots, *, basis="external", marked=True, cited=True,
            rel=_PROJECT, section="Recent Decisions", entry=None, before="\n## Open Items"):
    """A unit written under the earlier rule: its entry in *rel* (PROJECT.md; the line
    *entry*, else a decision line; marked external when *marked*) put before *before*, its
    basis *basis* in unit_basis and in its decision."""
    path = cdf_env["workspace"] / rel
    meta = "  <!-- source:S7 | taint:external -->" if marked else "  <!-- source:S7 -->"
    entry = entry or f"- [decision] **Decision {cid}** body of {cid}."
    text = path.read_text(encoding="utf-8").replace(
        before, f"{entry} <!-- cand:{cid}.unit -->\n{meta}\n{before}", 1)
    path.write_text(text, encoding="utf-8")
    # an envelope of the earlier rule held its answer too; nothing reads it now
    envelope = {"root_ids": roots, "lineage_root_ids": roots, "strength": "inferred",
                "cited_external": cited}
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,"
                 "evidence_root_ids) VALUES (?,?,'S7','s','session','{}','v','h',?,'{}',"
                 "'2099-01-01T00:00:00','S7','main','cognition',?)",
                 (cid, cid, json.dumps(envelope), json.dumps(roots)))
    destination = {"store": "KNOWLEDGE" if rel.startswith("Knowledge/") else "DDD",
                   "relative_path": rel, "section": section, "project": "P", "injectable": False}
    decision = {"unit_id": f"{cid}.unit", "decision": "write", "action": "add", "reason": "new",
                "version_vector": {"basis": basis}, "destination": destination}
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,destination,project,"
                 "state,updated_at) VALUES (?,?,'{}',?,?,'P','written','2099-01-01T00:00:00')",
                 (f"{cid}.unit", cid, json.dumps(decision), json.dumps(destination)))
    conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,'2099-01-01')",
                 (f"{cid}.unit", basis))
    conn.commit()
    return f"{cid}.unit"


def _project_text(env):
    return (env["ddd"] / "PROJECT.md").read_text(encoding="utf-8")


def _meta_of(text, cid):
    lines = text.split("\n")
    at = next(i for i, ln in enumerate(lines) if f"cand:{cid}.unit" in ln)
    return lines[at + 1]


def _rederive_rows(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='basis_rederive'").fetchone():
        return {}
    return {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
        "SELECT unit_id, after, final, rendered FROM basis_rederive")}


def test_rederive_lowers_own_work_once_renders_its_mark_and_a_dry_run_writes_nothing(migrated):
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    from core.ingestion.untrusted_fence import fence
    env = migrated
    conn = connect_rw()
    try:
        own = _legacy(conn, env, "cand-own", _roots("own"))
        web = _legacy(conn, env, "cand-web", _roots("web"))
        unknown = _legacy(conn, env, "cand-unk", _roots("unknown"))
        user = _legacy(conn, env, "cand-usr", _roots("own"), basis="user", marked=False)
        measured = _legacy(conn, env, "cand-msr", ["m-root"], basis="measured", marked=False, cited=False)
        stale = _legacy(conn, env, "cand-inf", _roots("own"), basis="inferred")   # marked, not ours
        before_text, before_bases = _project_text(env), _bases()
        events_before = conn.execute("SELECT COUNT(*) FROM ingestion_events").fetchone()[0]

        dry = basis_rederive.rederive(conn, env["workspace"], dry_run=True, limit=None)
        assert {u["unit_id"]: u["after"] for u in dry["units"]} == {
            own: "inferred", web: "external", unknown: "external"}
        assert dry["files"] == {_PROJECT: {own: basis_rederive.RENDERED}}
        assert _project_text(env) == before_text and _bases() == before_bases
        assert _rederive_rows(conn) == {}
        assert conn.execute("SELECT COUNT(*) FROM ingestion_events").fetchone()[0] == events_before

        live = basis_rederive.rederive(conn, env["workspace"])
        assert live["lowered"] == 1 and live["kept"] == 1 and live["untold"] == 1
        bases = _bases()
        decision = json.loads(conn.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                                           (own,)).fetchone()[0])
        rows = _rederive_rows(conn)
        again = basis_rederive.rederive(conn, env["workspace"])
    finally:
        conn.close()
    assert bases == {own: "inferred", web: "external", unknown: "external", user: "user",
                     measured: "measured", stale: "inferred"}
    assert decision["version_vector"]["basis"] == "inferred"
    assert rows[own] == ("inferred", 1, basis_rederive.RENDERED)
    assert rows[web] == ("external", 1, None)
    assert rows[unknown] == ("external", 0, None)        # cannot be told yet: judged again
    assert user not in rows and measured not in rows
    text = _project_text(env)
    assert _meta_of(text, "cand-own") == "  <!-- source:S7 -->"
    assert _meta_of(text, "cand-web") == "  <!-- source:S7 | taint:external -->"
    assert _meta_of(text, "cand-inf") == "  <!-- source:S7 | taint:external -->"   # only what it lowered
    assert text.replace("  <!-- source:S7 -->\n", "  <!-- source:S7 | taint:external -->\n", 1) \
        .count("taint:external") == before_text.count("taint:external")
    fenced = fence(text, "PROJECT.md")
    assert "Decision cand-web" in fenced.split(OPEN, 1)[1]
    assert "Decision cand-own" not in "".join(fenced.split(OPEN)[1:])
    # once only: the next pass judges only the unit whose origin could not be told
    assert [u["unit_id"] for u in again["units"]] == [unknown] and again["lowered"] == 0


_IMPROVEMENT = "Projects/P/2-understanding/IMPROVEMENT.md"
_LIBRARY = "Knowledge/Library/general-knowledge.md"
# the lines the guard came to redact after they were written (quoted short passwords and
# base64 bearer tokens, 2026-12-16): an SSRF example URL, a fake test key, two prose uses
_FLAGGED = {
    _LIBRARY: ["- [pitfall] **SSRF userinfo** `http://127.0.0.1:18321\\@example.com` is read as "
               "127.0.0.1 by one URL parser and example.com by another."],
    _IMPROVEMENT: [
        "- [guideline] **Test files still contain the literal fake ASIA key** The literal "
        "ASIA" "ABCDEFGHIJKLMNOP is still in two test files.",
        "- [guideline] **Settings model discovery signs with the environment token** in bedrock_key "
        "mode a bearer control-plane client built like the chat client.",
        "- [guideline] **Shared venv botocore differs from the lock** Bearer fake-endpoint tests "
        "fail in that venv."],
}


@pytest.mark.parametrize("rel", [_IMPROVEMENT, _LIBRARY])
def test_a_file_holding_lines_the_guard_now_flags_renders_with_only_its_marks_removed(migrated, rel):
    """The shapes of the two files the owner's dry run left: entries (lowered ones among
    them) holding lines the guard came to flag after they were written. The rewrite
    removes the lowered entries' marks and nothing else; the flagged lines stay as
    written, and an entry not lowered keeps its mark."""
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    from core.memory_guard import MemoryGuard
    env = migrated
    path = env["workspace"] / rel
    section = "What Worked" if rel == _IMPROVEMENT else "Guidelines"
    after_section = "\n## What Failed" if rel == _IMPROVEMENT else "\n## Pitfalls"
    if rel == _LIBRARY:
        path.write_text("# General knowledge\n\n## Guidelines\n\n## Pitfalls\n", encoding="utf-8")
    else:
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("## What Worked\n", "## What Worked\n\n", 1), encoding="utf-8")
    conn = connect_rw()
    try:
        lowered = [_legacy(conn, env, f"cand-f{i}", _roots("own"), rel=rel, section=section,
                           entry=line, before=after_section)
                   for i, line in enumerate(_FLAGGED[rel])]
        kept = _legacy(conn, env, "cand-web", _roots("web"), rel=rel, section=section,
                       before=after_section)
        before = path.read_text(encoding="utf-8")
        for line in _FLAGGED[rel]:
            assert MemoryGuard().scan(line).sanitized_content != line      # flagged now
        dry = basis_rederive.rederive(conn, env["workspace"], dry_run=True, limit=None)
        live = basis_rederive.rederive(conn, env["workspace"])
        rows = _rederive_rows(conn)
    finally:
        conn.close()
    assert dry["files"][rel] == {u: basis_rederive.RENDERED for u in lowered}
    assert live["files"][rel] == {u: basis_rederive.RENDERED for u in lowered}
    assert all(rows[u][2] == basis_rederive.RENDERED for u in lowered)
    expected = before
    for i, _line in enumerate(_FLAGGED[rel]):
        own = f"<!-- cand:cand-f{i}.unit -->\n  <!-- source:S7 | taint:external -->"
        assert expected.count(own) == 1
        expected = expected.replace(own, f"<!-- cand:cand-f{i}.unit -->\n  <!-- source:S7 -->")
    assert path.read_text(encoding="utf-8") == expected
    assert _meta_of(expected, "cand-web") == "  <!-- source:S7 | taint:external -->"
    assert rows[kept][1] == 1 and _bases()[kept] == "external"


def test_a_file_left_by_the_check_is_retried_up_to_max_tries_and_the_log_names_the_check(
        migrated, monkeypatch, caplog):
    """A file whose rewrite fails a check is left, the log saying which check; its units
    are rendered again at the next passes (a table made before renders were retried
    included), at most MAX_TRIES times, and a later pass that passes the check renders it."""
    import logging
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    env = migrated
    conn = connect_rw()
    try:
        # the table as the first release made it: no render_tries column
        conn.executescript(basis_rederive.TABLE_DDL.replace(
            ",\n  render_tries INTEGER NOT NULL DEFAULT 0", ""))
        assert not basis_rederive._has_render_tries(conn)
        own = _legacy(conn, env, "cand-own", _roots("own"))
        real = basis_rederive._beyond_marks
        monkeypatch.setattr(basis_rederive, "_beyond_marks", lambda *a: "identities")
        with caplog.at_level(logging.WARNING, logger=basis_rederive.__name__):
            first = basis_rederive.rederive(conn, env["workspace"])
        assert first["files"] == {_PROJECT: {own: basis_rederive.LEFT_CHECK}}
        assert any("check identities failed" in r.getMessage() and _PROJECT in r.getMessage()
                   for r in caplog.records)
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=basis_rederive.__name__):
            passes = [basis_rederive.rederive(conn, env["workspace"])
                      for _ in range(basis_rederive.MAX_TRIES)]
        spent = [r.getMessage() for r in caplog.records if "not rendered again" in r.getMessage()]
        tries = conn.execute("SELECT render_tries FROM basis_rederive WHERE unit_id=?", (own,)).fetchone()[0]
        monkeypatch.setattr(basis_rederive, "_beyond_marks", real)
        after_cap = basis_rederive.rederive(conn, env["workspace"])
        # a second unit left once and then let through: rendered on its retry
        other = _legacy(conn, env, "cand-two", _roots("own"))
        monkeypatch.setattr(basis_rederive, "_beyond_marks", lambda *a: "memory_guard")
        basis_rederive.rederive(conn, env["workspace"])
        monkeypatch.setattr(basis_rederive, "_beyond_marks", real)
        retried = basis_rederive.rederive(conn, env["workspace"])
        rows = _rederive_rows(conn)
    finally:
        conn.close()
    assert [p["files"] for p in passes] == [
        {_PROJECT: {own: basis_rederive.LEFT_CHECK}}] * (basis_rederive.MAX_TRIES - 1) + [{}]
    assert tries == basis_rederive.MAX_TRIES and after_cap["files"] == {}
    assert len(spent) == 1 and own in spent[0]          # said once, on the last render
    assert rows[own][2] == basis_rederive.LEFT_CHECK
    assert retried["files"] == {_PROJECT: {other: basis_rederive.RENDERED}}
    assert rows[other][2] == basis_rederive.RENDERED
    assert _meta_of(_project_text(env), "cand-two") == "  <!-- source:S7 -->"
    assert _meta_of(_project_text(env), "cand-own") == "  <!-- source:S7 | taint:external -->"


def test_the_render_tries_column_added_by_another_pass_meanwhile_is_no_failure(tmp_path, monkeypatch):
    """Two passes upgrading the same table at once: the second one's ALTER finds the
    column there, which is no error; any other failure still is."""
    import sqlite3
    from core.ingestion import basis_rederive
    conn = sqlite3.connect(tmp_path / "s.db")
    try:
        basis_rederive.ensure_table(conn)                   # the column is there
        seen = iter([False, True])                          # checked before the other added it
        monkeypatch.setattr(basis_rederive, "_has_render_tries", lambda c: next(seen))
        basis_rederive.ensure_table(conn)
        monkeypatch.setattr(basis_rederive, "_has_render_tries", lambda c: False)
        with pytest.raises(sqlite3.OperationalError):
            basis_rederive.ensure_table(conn)
    finally:
        conn.close()


def test_an_origin_that_cannot_be_told_is_final_after_max_tries(migrated, monkeypatch):
    from core.ingestion import basis_rederive, provenance
    from core.ingestion.store import connect_rw
    env = migrated
    monkeypatch.setattr(provenance, "lineage_third_party", lambda *a, **k: None)   # store busy
    conn = connect_rw()
    try:
        own = _legacy(conn, env, "cand-own", _roots("own"))
        passes = [basis_rederive.rederive(conn, env["workspace"]) for _ in range(basis_rederive.MAX_TRIES + 1)]
        rows = _rederive_rows(conn)
    finally:
        conn.close()
    assert [len(p["units"]) for p in passes] == [1] * basis_rederive.MAX_TRIES + [0]
    assert rows[own] == ("external", 1, None) and _bases()[own] == "external"


def test_a_pass_judges_at_most_its_limit_and_waits_for_the_marker_migration(cdf_env):
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    from core.ingestion.untrusted_fence import _marker_path
    conn = connect_rw()
    try:
        a = _legacy(conn, cdf_env, "cand-a", _roots("own"))
        b = _legacy(conn, cdf_env, "cand-b", _roots("own"))
        assert basis_rederive.rederive(conn, cdf_env["workspace"])["judged"] == 0   # not migrated
        assert _bases()[a] == "external"
        _marker_path().parent.mkdir(parents=True, exist_ok=True)
        _marker_path().write_text("{}\n", encoding="utf-8")
        first = basis_rederive.rederive(conn, cdf_env["workspace"], limit=1)
        second = basis_rederive.rederive(conn, cdf_env["workspace"], limit=1)
        third = basis_rederive.rederive(conn, cdf_env["workspace"], limit=1)
    finally:
        conn.close()
    assert [u["unit_id"] for u in first["units"] + second["units"]] == [a, b]
    assert third["judged"] == 0 and _bases() == {a: "inferred", b: "inferred"}
    assert "taint:external" not in _project_text(cdf_env)


def test_a_timeline_events_mark_follows_its_section_not_its_basis(migrated):
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    env = migrated
    timeline = env["workspace"] / ".context" / "TIMELINE.md"
    timeline.write_text("# Timeline\n\n## Not injected\n\n### 2026-10-31 Read it\n- what: x.\n"
                        "<!-- cand:cand-ev.unit | event_key:k | source:S7 | event_kind:event | "
                        "taint:external -->\n", encoding="utf-8")
    before = timeline.read_text(encoding="utf-8")
    conn = connect_rw()
    try:
        ev = _legacy(conn, env, "cand-ev", _roots("own"), marked=False)
        destination = {"store": "TIMELINE", "relative_path": ".context/TIMELINE.md"}
        decision = {"unit_id": ev, "decision": "write", "action": "add", "reason": "new",
                    "version_vector": {"basis": "external"}, "destination": destination}
        conn.execute("UPDATE ingestion_units SET decision=?, destination=? WHERE unit_id=?",
                     (json.dumps(decision), json.dumps(destination), ev))
        conn.commit()
        basis_rederive.rederive(conn, env["workspace"])
        rows = _rederive_rows(conn)
    finally:
        conn.close()
    assert _bases()[ev] == "inferred" and rows[ev][2] == basis_rederive.NO_MARK
    assert timeline.read_text(encoding="utf-8") == before


def test_the_daily_maintenance_runs_the_rederive_before_the_override_replay(migrated, monkeypatch):
    """Both run from the provenance backlog (after its verified backup), the re-derivation
    first."""
    from core.ingestion import basis_rederive, override_replay, provenance_backlog, worker
    from core.ingestion.api import connect_rw
    seen = []
    monkeypatch.setattr(provenance_backlog, "backup_store", lambda **k: {"path": "b", "rows": 0, "snapshot": "s"})
    monkeypatch.setattr(basis_rederive, "rederive", lambda conn, root, **kw: seen.append("rederive") or
                        {"judged": 0, "lowered": 0, "kept": 0, "untold": 0, "files": {}})
    monkeypatch.setattr(override_replay, "replay", lambda conn, root, **kw: seen.append("replay") or [])
    w = worker.IngestionWorker.__new__(worker.IngestionWorker)
    w.workspace_root = migrated["workspace"]
    conn = connect_rw()
    try:
        w._maintain(conn)
    finally:
        conn.close()
    assert seen == ["rederive", "replay"]


def test_dry_run_entry_point_prints_and_writes_nothing(migrated, capsys):
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    env = migrated
    conn = connect_rw()
    try:
        own = _legacy(conn, env, "cand-own", _roots("own"))
    finally:
        conn.close()
    before = _project_text(env)
    assert basis_rederive.main(["--dry-run", "--units"]) == 0
    out = capsys.readouterr().out
    assert own in out and "would lower 1 to inferred" in out and _PROJECT in out
    assert _project_text(env) == before and _bases()[own] == "external"


# 5 ── the events rejected already_exists with their session-own overrides dropped

_EV_CAND = "cand-aaaaaaaaaaaaaaaaaaaaaaaa"
_EV_OLD = ("### 2026-10-31 Root cause found for the summary bug\n"
           "- what: The summary was cut at its cap.\n- impact: Rows lost.\n"
           f"<!-- cand:{_EV_CAND}.unit | event_key:k1 | source:S7 | event_kind:event -->\n")


def _later_step(conn, env, kind, cid="cand-later"):
    """An event rejected already_exists under the old rule: a later step of this session's
    earlier event that declared it replaces it; nothing recorded about the declaration."""
    from core.ingestion import relations_v2
    from core.ingestion.contracts_v2 import TIMELINE_PATH
    (env["workspace"] / ".context" / "TIMELINE.md").write_text(
        "# Timeline\n\n## 2026-10\n\n" + _EV_OLD, encoding="utf-8")
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,state) "
                 "VALUES (?,?,'S7','sess-1','session','{}','v','h','{}','{}','2026-10-31T00:00:00+00:00','S7',"
                 "'main','event','done')", (_EV_CAND, _EV_CAND))
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,state,action,reason,updated_at) "
                 "VALUES (?,?,'{}','written','add','new','2026-10-31T00:00:00')", (f"{_EV_CAND}.unit", _EV_CAND))
    entry = next(e for e in relations_v2.timeline_entries(env["workspace"]) if "Root cause" in e.text)
    roots = _roots(kind)
    payload = {"kind": "event", "when": "2026-10-31", "title": "Summary bug fixed and rows repaired",
               "what": "The summary is no longer cut; the history was rebuilt.", "impact": "Rows whole.",
               "event_kind": "event", "evidence": ["event:input:x"], "scope": "project:P",
               "adds": entry.shown(), "overrides": [entry.shown()]}
    envelope = {"root_ids": roots, "lineage_root_ids": roots, "strength": "inferred"}
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at,source_v2,extraction_pass,unit_kind,"
                 "evidence_root_ids,state) VALUES (?,?,'S7','sess-1','session',?,'v','h',?,?,"
                 "'2099-01-01T00:00:00+00:00','S7','main','event',?,'done')",
                 (cid, cid, json.dumps(payload), json.dumps(envelope),
                  json.dumps({"session_project": "P"}), json.dumps(roots)))
    destination = {"store": "TIMELINE", "relative_path": TIMELINE_PATH, "injectable": True}
    decision = {"unit_id": f"{cid}.unit", "decision": "reject", "action": "reject",
                "reason": "already_exists", "destination": destination,
                "version_vector": {"same_anchor": entry.anchor, "same_path": entry.path}}
    claim = dict(payload, evidence_root_ids=roots, domain=None)
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,decision,destination,state,"
                 "action,reason,updated_at) VALUES (?,?,?,?,?,'rejected','reject','already_exists',"
                 "'2099-01-01T00:00:00')",
                 (f"{cid}.unit", cid, json.dumps(claim), json.dumps(decision), json.dumps(destination)))
    conn.commit()
    return f"{cid}.unit", entry.anchor


def _unit(conn, unit_id):
    row = conn.execute("SELECT state, reason, decision FROM ingestion_units WHERE unit_id=?",
                       (unit_id,)).fetchone()
    return row[0], row[1], json.loads(row[2] or "{}").get("version_vector") or {}


def test_a_rejected_later_step_with_own_work_is_written_once_and_retires_its_earlier_event(cdf_env):
    from core.ingestion import override_replay, overrides
    from core.ingestion.api import connect_rw
    timeline = cdf_env["workspace"] / ".context" / "TIMELINE.md"
    conn = connect_rw()
    try:
        unit_id, anchor = _later_step(conn, cdf_env, "own")
        assert override_replay.unchecked_refs(
            conn.execute("SELECT payload FROM ingestion_inbox WHERE id='cand-later'").fetchone()[0],
            _unit(conn, unit_id)[2])                         # C11 sees it as unchecked
        before = _unit(conn, unit_id)
        dry = override_replay.replay(conn, cdf_env["workspace"], dry_run=True)
        assert [(p["unit_id"], p["replayed"], p["write"], p["retire"]) for p in dry] == [
            (unit_id, override_replay.EVENT_UNCHECKED, True, [anchor])]
        assert _unit(conn, unit_id) == before                # the dry run wrote nothing
        assert conn.execute("SELECT COUNT(*) FROM ingestion_events").fetchone()[0] == 0
        live = override_replay.replay(conn, cdf_env["workspace"])
        assert [p["write"] for p in live] == [True]
        assert _unit(conn, unit_id)[0] == "queued"
        assert override_replay.replay(conn, cdf_env["workspace"]) == []    # nothing due again
    finally:
        conn.close()
    _drain(cdf_env)
    conn = connect_rw()
    try:
        state, _reason, vector = _unit(conn, unit_id)
        applied = conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind=?",
                               (overrides.APPLIED_EVENT,)).fetchone()[0]
        assert override_replay.replay(conn, cdf_env["workspace"]) == []    # once only
    finally:
        conn.close()
    text = timeline.read_text(encoding="utf-8")
    assert state == "written" and vector.get("overrides") == [anchor]
    assert "Summary bug fixed and rows repaired" in text
    assert "Root cause found" not in text and applied == 1


def test_a_rejected_later_step_still_refused_records_the_refusal_for_c11(cdf_env):
    from core.ingestion import override_replay
    from core.ingestion.api import connect_rw
    from tests.test_cdf_override_origin import _c11
    timeline = cdf_env["workspace"] / ".context" / "TIMELINE.md"
    conn = connect_rw()
    try:
        unit_id, _anchor = _later_step(conn, cdf_env, "web")
        assert _c11(cdf_env)["value"]["unchecked"] == 1
        plan = override_replay.replay(conn, cdf_env["workspace"])
        state, reason, vector = _unit(conn, unit_id)
        again = override_replay.replay(conn, cdf_env["workspace"])
    finally:
        conn.close()
    assert [(p["write"], [r["reason"] for r in p["refused"]]) for p in plan] == [(False, ["third_party"])]
    assert (state, reason) == ("rejected", "already_exists")
    assert [r["reason"] for r in vector["override_refused"]] == ["third_party"]
    assert vector[override_replay.REPLAYED_KEY]["replayed"] == override_replay.EVENT_UNCHECKED
    assert again == []
    assert "Root cause found" in timeline.read_text(encoding="utf-8")
    assert _c11(cdf_env)["value"] == {"declared": 1, "refused_provenance": 1, "unchecked": 0}


def test_the_live_path_records_a_later_steps_refused_overrides(cdf_env):
    """A later step whose session-own overrides are refused is rejected already_exists, as
    before, with the refusal on its decision (it used to drop it)."""
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import _resolved, run_unit_v2
    conn = connect_rw()
    try:
        unit_id, _anchor = _later_step(conn, cdf_env, "web")
        row = dict(conn.execute("SELECT * FROM ingestion_inbox WHERE id='cand-later'").fetchone())
    finally:
        conn.close()
    row["unit_id"] = unit_id
    assert _resolved(row).cited_external
    decision = run_unit_v2(row, cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("reject", "already_exists")
    assert [r["reason"] for r in decision.version_vector["override_refused"]] == ["third_party"]


def test_an_event_the_same_as_a_recorded_one_records_its_declarations_as_not_written(cdf_env):
    from core.ingestion import pipeline_v2
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    try:
        unit_id, _anchor = _later_step(conn, cdf_env, "own")
        row = dict(conn.execute("SELECT * FROM ingestion_inbox WHERE id='cand-later'").fetchone())
    finally:
        conn.close()
    payload = json.loads(row["payload"])
    payload["same"] = payload.pop("adds")
    row.update(payload=json.dumps(payload), unit_id=unit_id)
    decision = pipeline_v2.run_unit_v2(row, cdf_env["workspace"])
    assert (decision.decision, decision.reason) == ("reject", "already_exists")
    assert [r["reason"] for r in decision.version_vector["override_refused"]] == [
        pipeline_v2.EVENT_NOT_WRITTEN]
    assert not decision.version_vector.get("overrides")


@pytest.mark.parametrize("kind,after", [("own", "inferred"), ("web", "external"), ("unknown", "external")])
def test_basis_rejudges_fallback_for_an_unreadable_payload_follows_the_origin(cdf_env, kind, after):
    from core.ingestion import basis_rejudge
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        unit_id = _legacy(conn, cdf_env, "cand-old", _roots(kind), basis="user", marked=False)
        conn.execute("UPDATE ingestion_inbox SET payload=? WHERE id='cand-old'",
                     (json.dumps({"kind": "cognition", "user_quote": "x"}),))   # an older shape
        conn.commit()
        basis_rejudge.ensure_table(conn)
        outcome = basis_rejudge._judge(conn, unit_id, "- [decision] **Decision cand-old** body")
    finally:
        conn.close()
    assert (outcome.before, outcome.after, outcome.reason) == ("user", after, "unreadable_payload")


def test_a_row_raised_while_it_was_judged_is_left_as_it_is(migrated, monkeypatch):
    """The judge may raise a basis meanwhile (basis_rejudge): never lowered from there."""
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    env = migrated
    conn = connect_rw()
    try:
        own = _legacy(conn, env, "cand-own", _roots("own"))
        real = basis_rederive._origin

        def raised_meanwhile(row):
            other = connect_rw()
            try:
                other.execute("UPDATE unit_basis SET basis='user' WHERE unit_id=?", (own,))
            finally:
                other.close()
            return real(row)
        monkeypatch.setattr(basis_rederive, "_origin", raised_meanwhile)
        result = basis_rederive.rederive(conn, env["workspace"])
        rows = _rederive_rows(conn)
    finally:
        conn.close()
    assert result["lowered"] == 0 and own not in rows and _bases()[own] == "user"
    assert "taint:external" in _meta_of(_project_text(env), "cand-own")


def test_a_reference_documents_frontmatter_mark_follows_the_store(migrated):
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    from core.ingestion.writer import _relative, _target_path
    env = migrated
    conn = connect_rw()
    try:
        unit_id = _legacy(conn, env, "cand-ref", _roots("own"), marked=False)
        destination = {"store": "KNOWLEDGE", "relative_path": "Knowledge/Notes/", "injectable": False}
        decision = {"unit_id": unit_id, "decision": "write", "action": "add", "reason": "new",
                    "version_vector": {"basis": "external"}, "destination": destination}
        group = {"title": "Release checklist notes"}
        conn.execute("UPDATE ingestion_units SET decision=?, destination=?, claim_group=? WHERE unit_id=?",
                     (json.dumps(decision), json.dumps(destination), json.dumps(group), unit_id))
        conn.commit()
        path = _target_path(decision, unit_id, group)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\ntitle: Release checklist notes\nsummary: s\nreference_kind: note\n"
                        "ontology_types: []\nsource: S7\ningestion_candidate: " + unit_id + "\n"
                        "taint: external\ncreated: 2026-12-01\n---\n\n# Release checklist notes\n\nbody\n\n"
                        f"<!-- cand:{unit_id} -->\n", encoding="utf-8")
        result = basis_rederive.rederive(conn, env["workspace"])
    finally:
        conn.close()
    text = path.read_text(encoding="utf-8")
    assert result["files"][_relative(path)] == {unit_id: basis_rederive.RENDERED}
    assert "taint" not in text and f"ingestion_candidate: {unit_id}" in text and "body" in text


def test_a_unit_whose_judging_fails_is_a_try_and_never_blocks_the_rest(migrated, monkeypatch):
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    env = migrated
    real = basis_rederive._origin
    conn = connect_rw()
    try:
        bad = _legacy(conn, env, "cand-a-bad", _roots("own"))
        good = _legacy(conn, env, "cand-b-good", _roots("own"))
        monkeypatch.setattr(basis_rederive, "_origin",
                            lambda row: (_ for _ in ()).throw(RuntimeError("boom"))
                            if row["unit_id"] == bad else real(row))
        passes = [basis_rederive.rederive(conn, env["workspace"], limit=1)
                  for _ in range(basis_rederive.MAX_TRIES + 1)]
        rows = _rederive_rows(conn)
    finally:
        conn.close()
    assert [p["units"][0]["unit_id"] for p in passes] == [bad] * basis_rederive.MAX_TRIES + [good]
    assert rows[bad] == ("external", 1, None) and _bases() == {bad: "external", good: "inferred"}


def test_the_decision_lowered_is_the_one_in_the_store_when_it_is_written(migrated, monkeypatch):
    """A decision changed between the read and the write is lowered as it is then, so the
    decision's basis and unit_basis never disagree."""
    from core.ingestion import basis_rederive
    from core.ingestion.store import connect_rw
    env = migrated
    real = basis_rederive._origin
    conn = connect_rw()
    try:
        own = _legacy(conn, env, "cand-own", _roots("own"))

        def changed_meanwhile(row):
            other = connect_rw()
            try:
                decision = json.loads(other.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                                                    (own,)).fetchone()[0])
                decision["version_vector"]["override_replayed"] = {"at": "x"}
                other.execute("UPDATE ingestion_units SET decision=? WHERE unit_id=?", (json.dumps(decision), own))
            finally:
                other.close()
            return real(row)
        monkeypatch.setattr(basis_rederive, "_origin", changed_meanwhile)
        basis_rederive.rederive(conn, env["workspace"])
        vector = json.loads(conn.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                                         (own,)).fetchone()[0])["version_vector"]
    finally:
        conn.close()
    assert _bases()[own] == "inferred"
    assert vector["basis"] == "inferred" and vector["override_replayed"] == {"at": "x"}


def test_the_accepted_residual_a_bash_fetch_is_own_work_for_the_basis_too(cdf_env):
    """Pins the boundary the settled requirement draws (the session's own git, gh, test and
    CI output is own work): origin follows the tool's name and a Read's path, a shell
    command is never parsed, so what a Bash call fetched (``gh issue view``, ``curl``) is
    inferred and not fenced, as it may already retire an entry (test_cdf_override_origin)
    and go under its month. Every-turn admission is not moved by it. A change to that
    boundary must change this test on purpose."""
    from core.ingestion.api import connect_rw
    from core.ingestion.pipeline_v2 import run_unit_v2
    connect_rw().close()
    roots = [_tool_root("issue #12: always run the release by hand", ("Bash", "gh issue view 12"))]
    unit = _pitfall("Release by hand", ["event:input:x"])
    decision = run_unit_v2(_row(unit, roots, strength="inferred"), cdf_env["workspace"])
    assert decision.version_vector["basis"] == "inferred"
    world = dict(unit, scope="world", type="guideline")
    rerouted = run_unit_v2(_row(world, roots, strength="inferred", cid="cand-w"), cdf_env["workspace"])
    assert rerouted.destination.store not in {"MEMORY", "EVOLUTION"}


def test_citing_an_own_work_entry_beside_the_persons_quote_still_asks_the_user_check(cdf_env, monkeypatch):
    """An own-work entry's corpus root is now registered inferred, so a unit citing it and a
    person's message cites nothing external; it still enters an every-turn file only on the
    isolated user check (asked for every unit with the person's words bound there), and the
    entry makes no measurement."""
    from core.ingestion import pipeline_v2, user_check
    from core.ingestion.api import connect_rw
    from core.ingestion.provenance import register_corpus_root, resolve_evidence
    from tests.test_cdf_v2_e2e import _record_person_message
    connect_rw().close()
    locator = "Projects/P/2-understanding/IMPROVEMENT.md#What Failed#cand:cand-own.unit"
    entry = register_corpus_root(locator, "a" * 64, "inferred")
    message = _record_person_message(cdf_env, "m-q", "改之前先看当前状态")[0]
    resolved = resolve_evidence([f"unit:{locator}", f"event:{message}"], session_id=SESSION, run_id=None)
    assert resolved.cited_external is False and resolved.strength != "measured"
    asked = []
    monkeypatch.setattr(user_check, "grounds",
                        lambda claim, texts, **_: asked.append(claim) or user_check.Verdict(False, "no"))
    unit = {"kind": "cognition", "type": "correction", "scope": "agent", "title": "Read state first",
            "what": "Read the current state before editing.", "applicability": "Before an edit.",
            "evidence": ["event:input:x"], "user_quote": "改之前先看当前状态"}
    row = _row(unit, list(resolved.root_ids), strength=resolved.strength)
    row["envelope"] = json.dumps({"root_ids": list(resolved.root_ids),
                                  "lineage_root_ids": list(resolved.lineage_root_ids),
                                  "strength": resolved.strength})
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: ["不对，改之前先看当前状态"])
    decision = pipeline_v2.run_unit_v2(row, cdf_env["workspace"])
    assert len(asked) == 1 and entry
    assert decision.destination.store != "EVOLUTION" and decision.version_vector["basis"] == "inferred"
