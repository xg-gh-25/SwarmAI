"""The monthly brain mistake audit (design docs/design/2026-10-30-brain-driven.md §2.8): the
model judges what a mistake needed and which entry states it; whether that entry was in
the brain beforehand and whether it was delivered come from the records; the job writes
only its report."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 1, 2, tzinfo=timezone.utc)          # audits 2026-11
TECH = """# Tech

## Runtime Traps

- [pitfall] **Relay filter checks every session id field** A proxy event filter must check
  newSessionId too, not only sessionId. (2026-11-02)
- [pitfall] **Body cap counts decoded bytes** A size cap must bound the decompressed body. (2026-11-03)
- [pitfall] **Late lesson about lock order** Take the spawn lock first. (2026-11-25)
- [pitfall] **Old retry rule** Retry a failed send three times. (2026-11-01)
"""
FINDINGS = {
    "CF-1": "The filter checked only sessionId; newSessionId rebinds the tab.",
    "CF-2": "The cap counted compressed bytes; a gzip body expands past it.",
    "CF-3": "The lock order was reversed and deadlocked.",
    "CF-4": "Sending retried forever instead of failing loudly.",
    "CF-5": "Wording nit in a comment.",
    "CF-6": "A mistake no entry covers at all.",
}
# the search words the model gives (a real model names the solution, not the symptom)
QUERY = {"CF-1": "relay filter session id newSessionId", "CF-2": "body cap decoded bytes",
         "CF-3": "lock order spawn lock", "CF-4": "retry failed send"}
# needed knowledge -> (index into the candidates whose head contains this word, stale)
MATCH = {"CF-1": ("Relay filter", False), "CF-2": ("Body cap", False),
         "CF-3": ("Late lesson", False), "CF-4": ("Old retry", True), "CF-6": (None, False)}


def _hashes(ws: Path) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(ws.rglob("*.md")) if "JobResults" not in str(p)}


def _a_record_before_the_month():
    """The CDF records began before the audited month (else the month is skipped)."""
    from core.ingestion.api import connect_rw
    conn = connect_rw()
    conn.execute("INSERT OR IGNORE INTO ingestion_writes(op_id,op_kind,target_path,step,created_at,updated_at) "
                 "VALUES ('w0','user_edit','x','done','2026-10-01T00:00:00+00:00','2026-10-01T00:00:00+00:00')")
    conn.commit()
    conn.close()


def _setup(cdf_env, *, knowledge_ids=()):
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    (cdf_env["ddd"] / "TECH.md").write_text(TECH, encoding="utf-8")
    run = ws / "Projects/P/.artifacts/runs/run_x"
    (run / "artifacts").mkdir(parents=True, exist_ok=True)
    (run / "run.json").write_text(json.dumps({"created_at": "2026-11-20T08:00:00+00:00",
                                              "project": "P"}))
    (run / "run_audit.json").write_text(json.dumps({"details": {"findings": [
        {"canonical_id": cid, "claim": claim, "severity": "MEDIUM"} for cid, claim in FINDINGS.items()]}}))
    (run / "artifacts/knowledge.md").write_text(
        "# Knowledge\n\n" + "\n".join(f"- `{i}` · TECH.md#Runtime Traps" for i in knowledge_ids))
    return ws


def _ask(prompt: str, schema: dict) -> dict:
    if "items" in schema["properties"]:
        return {"items": [{"id": cid, "real": cid != "CF-5", "class": "A",
                           "knowledge": f"needed for {cid}", "query": QUERY.get(cid, claim)}
                          for cid, claim in FINDINGS.items() if f"id={cid} " in prompt]}
    cid = prompt.split("Needed knowledge: needed for ", 1)[1].split("\n", 1)[0]
    head, stale = MATCH[cid]
    entries = [line for line in prompt.splitlines() if line.startswith("[")]
    idx = next((i for i, e in enumerate(entries) if head and head in e), -1)
    return {"reasoning": "stub", "matches": [idx] if idx >= 0 else [],
            "stale": [idx] if stale and idx >= 0 else []}


def _ids(ws: Path) -> dict[str, str]:
    from core import addressing
    return {u.title: u.id for u in addressing.ddd_units("P").units}


def test_each_outcome_comes_from_the_records(cdf_env):
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)
    ids = _ids(ws)
    delivered = next(i for t, i in ids.items() if "Relay filter" in t)
    _setup(cdf_env, knowledge_ids=[delivered])
    before = _hashes(ws)
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=_ask, now=NOW)
    assert res["status"] == "success"
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    got = {r["id"]: r["outcome"] for r in data["rows"]}
    assert got == {"CF-1": "送到仍犯",          # written 11-02, in the run's handout
                   "CF-2": "有但没送到",        # written 11-03, not handed out
                   "CF-3": "事先没有",          # written 11-25, after the mistake (11-20)
                   "CF-4": "DDD 内容过时",      # the model says the entry is contradicted
                   "CF-6": "事先没有"}          # no entry states it
    assert "CF-5" not in got                    # not a real mistake
    assert data["month"] == "2026-11" and data["table"]["A"]["事先没有"] == 2
    assert _hashes(ws) == before                # read-only: no main file changed


def test_the_report_compares_with_the_baseline_and_counts_the_month(cdf_env):
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import OUTCOMES, run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)
    out = ws / "Knowledge/JobResults"
    out.mkdir(parents=True, exist_ok=True)
    base = {c: {o: 0 for o in OUTCOMES} for c in "ABC"}
    base["A"]["事先没有"] = 10
    (out / f"2026-10-30-brain-mistake-audit.json").write_text(json.dumps(
        {"baseline": "2026-10-30 基线", "table": base}, ensure_ascii=False), encoding="utf-8")
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=_ask, now=NOW)
    md = Path(res["output_path"]).read_text(encoding="utf-8")
    assert " (baseline 10)" in md and "Compared with: 2026-10-30 基线" in md
    assert "## 2. Changes to the brain this month" in md and "## 3. Open conflicts" in md


def test_a_failed_model_call_fails_the_audit_and_keeps_the_last_report(cdf_env):
    """A model call that fails (no answer) is not "the model could not judge": an audit
    run while Midway had expired wrote "0 real mistakes, 113 unjudged" for 2026-10. The run
    fails, writes nothing, and the month's report already on disk stays as it was."""
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)
    out = ws / "Knowledge/JobResults"
    out.mkdir(parents=True, exist_ok=True)
    kept = out / "2026-11-brain-mistake-audit.json"
    kept.write_text('{"month": "2026-11", "table": {}, "rows": []}', encoding="utf-8")

    def broken(prompt, schema):
        raise RuntimeError("model down")
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=broken, now=NOW)
    assert res["status"] == "failed" and res["output_path"] is None
    assert "model down" in res["error"]
    assert kept.read_text(encoding="utf-8") == '{"month": "2026-11", "table": {}, "rows": []}'
    assert not (out / "2026-11-brain-mistake-audit.md").exists()


def test_an_expired_sign_in_is_an_auth_failure_the_scheduler_retries(cdf_env):
    from core.aws_account import NeedsLogin
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)

    def expired(prompt, schema):
        raise NeedsLogin("Midway has expired: run `mwinit -f`")
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=expired, now=NOW)
    assert res["status"] == "auth_failed" and res["output_path"] is None


def test_one_unusable_reply_leaves_its_mistake_unjudged_and_the_report_is_written(cdf_env):
    """One reply cut at the limit cost the whole month's report, twice after two hours of
    calls, and "max_tokens" in its text read as an expired sign-in: the person was asked to
    sign in while the sign-in worked."""
    from core.ingestion.api import connect_rw
    from jobs.bedrock import StructuredOutputError
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)
    cut = StructuredOutputError("truncated", "", "reply reached max_tokens=4000")

    def one_cut(prompt, schema):
        if prompt.startswith("Needed knowledge: needed for CF-2\n"):
            raise cut
        return _ask(prompt, schema)
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=one_cut, now=NOW)
    assert res["status"] == "success"
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert data["unjudged"] == 1 and "CF-2" not in {r["id"] for r in data["rows"]}
    assert {"CF-1", "CF-3"} <= {r["id"] for r in data["rows"]}


def test_no_usable_reply_at_all_fails_the_audit_and_is_no_sign_in_failure(cdf_env):
    from core.ingestion.api import connect_rw
    from jobs.bedrock import StructuredOutputError
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)

    def cut(prompt, schema):
        raise StructuredOutputError("truncated", "", "reply reached max_tokens=4000")
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=cut, now=NOW)
    assert res["status"] == "failed" and res["output_path"] is None


def test_a_model_answer_without_an_item_is_still_unjudged(cdf_env):
    """The model answered but left a mistake out: that one is unjudged, the report is written."""
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)

    def silent(prompt, schema):
        return {"items": []} if "items" in schema["properties"] else {"match": -1, "stale": False}
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=silent, now=NOW)
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert res["status"] == "success" and data["unjudged"] == len(FINDINGS)


def test_the_executor_passes_an_auth_failure_through(monkeypatch):
    from jobs import executor
    from jobs.handlers import brain_mistake_audit
    monkeypatch.setattr(brain_mistake_audit, "run_brain_mistake_audit",
                        lambda config=None, **_: {"status": "auth_failed", "summary": "s", "error": "e",
                                                  "output_path": None})
    assert executor._audit_status({"status": "auth_failed"}) == "auth_failed"
    assert executor._audit_status({"status": "success"}) == "success"
    assert executor._audit_status({"status": "weird"}) == "failed"


def test_the_job_is_registered_monthly():
    from jobs.system_jobs import SYSTEM_JOBS
    job = next(j for j in SYSTEM_JOBS if j.id == "brain-mistake-audit")
    assert job.type == "brain_mistake_audit" and job.schedule.split()[2:] == ["1", "*", "*"]


def test_an_entry_written_the_day_of_the_mistake_was_not_there_before():
    from jobs.handlers.brain_mistake_audit import _outcome
    assert _outcome("2026-11-20", "2026-11-20", True, False) == "事先没有"
    assert _outcome("2026-11-19", "2026-11-20", True, False) == "送到仍犯"


def test_a_month_before_the_records_is_skipped_and_reports_are_named_by_month(cdf_env):
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = cdf_env["workspace"]
    (cdf_env["ddd"] / "TECH.md").write_text(TECH, encoding="utf-8")
    early = run_brain_mistake_audit({"workspace": str(ws)}, ask=_ask, now=NOW)
    assert early["status"] == "skipped" and early["output_path"] is None
    _setup(cdf_env)
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=_ask, now=NOW)
    assert Path(res["output_path"]).name == "2026-11-brain-mistake-audit.md"


def test_the_model_reads_each_mistake_and_entry_whole():
    """Cut at 800 / 900 characters, a mistake or an entry could read as lacking what it
    says further on, which the chain then counts as missing knowledge."""
    from jobs.handlers import brain_mistake_audit as audit
    tail = "THE-DECISIVE-TAIL"
    long_mistake = "x " * 600 + tail
    seen = []

    def ask(prompt, schema):
        seen.append(prompt)
        return {"verdicts": [], "match": -1, "stale": False, "reasoning": "r"}
    audit._classify([{"id": "m1", "mode": "chat", "project": "P", "mistake": long_mistake}], ask)
    audit._match({"knowledge": "k", "mistake": "m"}, [{"text": "y " * 600 + tail}], ask)
    assert all(tail in p for p in seen) and len(seen) == 2


def test_a_correction_is_collected_whole():
    import json as _json
    import sqlite3 as _sq
    from jobs.handlers import brain_mistake_audit as audit
    conn = _sq.connect(":memory:")
    conn.execute("CREATE TABLE ingestion_inbox (id TEXT, payload TEXT, project_snapshot TEXT, source_ref TEXT)")
    conn.execute("CREATE TABLE ingestion_units (unit_id TEXT, candidate_id TEXT, state TEXT, updated_at TEXT)")
    what = "w " * 600 + "THE-DECISIVE-TAIL"
    conn.execute("INSERT INTO ingestion_inbox VALUES ('c1', ?, '{}', 's')",
                 (_json.dumps({"type": "correction", "title": "t", "what": what}),))
    conn.execute("INSERT INTO ingestion_units VALUES ('u1', 'c1', 'written', '2026-10-15T00:00:00')")
    (item,) = audit._corrections(conn, "2026-10-01", "2026-11-01")
    assert item["mistake"].endswith("THE-DECISIVE-TAIL")


def test_open_conflicts_are_only_those_whose_two_entries_are_both_in_force(cdf_env):
    """The retired verify judge wrote a unit beside an entry it said it contradicts; 56
    such pairs were listed as open in 2026-10 though most had been settled since. A pair
    is open only while both entries are still in their files."""
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    ws = _setup(cdf_env)
    tech = cdf_env["ddd"] / "TECH.md"
    tech.write_text(TECH + "\n- [decision] **Open pair new side** Still here. <!-- cand:cand-open.unit -->\n"
                    "- [decision] **Old side of the open pair** Still here. <!-- cand:cand-old.unit -->\n"
                    "- [decision] **Settled pair new side** Here. <!-- cand:cand-settled.unit -->\n",
                    encoding="utf-8")
    old = "Projects/P/2-understanding/TECH.md#Runtime Traps#cand:cand-old.unit"
    gone = "Projects/P/2-understanding/TECH.md#Runtime Traps#cand:cand-gone.unit"
    conn = connect_rw()
    for uid, title, target in (("cand-open", "Open pair new side", old),
                               ("cand-settled", "Settled pair new side", gone)):
        decision = {"card3": {"hits": [{"anchor": target}]},
                    "version_vector": {"verify": {"hits": [{"anchor": "h1", "relation": "contradicts"}]}}}
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at) VALUES (?,?,'S7','s','session',?,'v','h',"
                     "'{}','{}','2026-11-10T00:00:00+00:00')", (uid, uid, json.dumps({"title": title})))
        conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,state,action,reason,decision,"
                     "updated_at) VALUES (?,?,'{}','written','add','contradicts',?,'2026-11-10T00:00:00+00:00')",
                     (uid + ".unit", uid, json.dumps(decision)))
        conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,unit_id,target_path,step,created_at,updated_at) "
                     "VALUES (?,'ingestion_unit',?,'Projects/P/2-understanding/TECH.md','done',"
                     "'2026-11-10T00:00:00+00:00','2026-11-10T00:00:00+00:00')", ("w-" + uid, uid + ".unit"))
    conn.commit()
    conn.close()
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=_ask, now=NOW)
    md = Path(res["output_path"]).read_text(encoding="utf-8")
    section = md.split("## 3. Open conflicts", 1)[1]
    assert "Open pair new side" in section and "Settled pair new side" not in section


# ── what the brain held: the routed project, the General Brain, repeats, archives ──

def _correction(conn, cid, title, *, session, at, project=None, repeats=None):
    """A written chat correction as CDF stores it: the session's detected project
    (``project_snapshot``) empty, the project CDF routed the unit to on the unit."""
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at) VALUES (?,?,'S7',?,'session',?,'v','h',"
                 "'{}','{}',?)", (cid, cid, session, json.dumps({"type": "correction", "title": title,
                                                                "what": title}), at))
    decision = {"version_vector": {"repeats": repeats}} if repeats else {}
    conn.execute("INSERT INTO ingestion_units(unit_id,candidate_id,claim_group,state,action,reason,decision,"
                 "project,updated_at) VALUES (?,?,'{}','written','add','r',?,?,?)",
                 (cid + ".unit", cid, json.dumps(decision), project, at))
    conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,unit_id,target_path,step,created_at,updated_at) "
                 "VALUES (?,'ingestion_unit',?,'x','done',?,?)", ("w-" + cid, cid + ".unit", at, at))


def _usage(conn, anchor, at):
    conn.execute("INSERT INTO unit_usage(anchor,kind,session_id,at) VALUES (?,'recall_injected','s',?)",
                 (anchor, at))


def _anchor(ws, path, word):
    from core.ingestion.units import parse_units
    return next(u.anchor for u in parse_units(path, root=ws) if word in u.text)


def _chat_ask(heads: dict, knowable: dict | None = None, first: dict | None = None):
    """The model stub for chat corrections: the knowledge is the correction's title; the
    entries stating it are those containing any of ``heads[title]``."""
    def ask(prompt, schema):
        if "items" in schema["properties"]:
            items = []
            for line in prompt.splitlines():
                if line.startswith("- id="):
                    cid = line.split("id=", 1)[1].split(" ", 1)[0]
                    title = line.split("): ", 1)[1].split(" ", 1)[0]
                    items.append({"id": cid, "real": True, "class": "C", "knowledge": title,
                                  "query": " ".join(heads.get(title, [title])),
                                  "knowable": (knowable or {}).get(cid, True),
                                  "first_stated": (first or {}).get(cid, False)})
            return {"items": items}
        need = prompt.split("Needed knowledge: ", 1)[1].split("\n", 1)[0]
        entries = re.split(r"\n(?=\[\d+\] )", prompt)[1:]        # whole, as the model reads them
        hits = [i for i, e in enumerate(entries) if any(h in e for h in heads.get(need, []))]
        return {"reasoning": "stub", "matches": hits, "stale": []}
    return ask


def _run(ws, ask):
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=ask, now=NOW)
    assert res["status"] == "success", res
    return json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))


def test_a_correction_is_judged_against_the_brains_cdf_routed_it_to(cdf_env):
    """Chat corrections carry no detected project (``project_snapshot`` is empty for most
    sessions) but CDF routes each unit to a project or the General Brain. Reading the
    snapshot sent every one past its DDD, and the General Brain was never searched: 106
    of 111 October mistakes read as "not in the brain"."""
    from core.ingestion.api import connect_rw
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    (cdf_env["ddd"] / "TECH.md").write_text(TECH, encoding="utf-8")
    lib = ws / "Knowledge/Library/lessons.md"
    lib.write_text("# Lessons\n\n## Pitfalls\n\n- [pitfall] **Price catalog first** Look up the exact "
                   "model price before comparing costs. (2026-11-05)\n", encoding="utf-8")
    conn = connect_rw()
    _correction(conn, "cand-p1", "relayfilter", session="s1", at="2026-11-20T08:00:00+00:00", project="P")
    _correction(conn, "cand-g1", "pricecatalog", session="s2", at="2026-11-21T08:00:00+00:00")
    _usage(conn, _anchor(ws, lib, "Price catalog"), "2026-11-10T00:00:00+00:00")
    conn.commit()
    conn.close()
    data = _run(ws, _chat_ask({"relayfilter": ["Relay filter"], "pricecatalog": ["Price catalog"]}))
    got = {r["id"]: r["outcome"] for r in data["rows"]}
    assert got == {"cand-p1.unit": "有但没送到",     # in P's DDD since 11-02, never recalled
                   "cand-g1.unit": "送到仍犯"}       # in the General Brain, recalled 11-10


def test_a_correction_cdf_recorded_as_a_repeat_had_its_knowledge_beforehand(cdf_env):
    """The agent that held the conversation declared the correction repeats an earlier one
    and CDF resolved it to that entry: the knowledge was in EVOLUTION, in the prompt every
    turn. A repeat of the same conversation's own entry is no second occurrence."""
    from core.ingestion.api import connect_rw
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    evo = ws / ".context/EVOLUTION.md"
    evo.write_text("# Evolution\n\n## Corrections Captured\n\n- [correction] **Reply in Chinese** Answer "
                   "a Chinese message in Chinese. <!-- cand:cand-e1.unit -->\n\n## Competence Learned\n",
                   encoding="utf-8")
    anchor = ".context/EVOLUTION.md#Corrections Captured#cand:cand-e1.unit"
    conn = connect_rw()
    _correction(conn, "cand-e1", "chinese", session="s-old", at="2026-11-05T08:00:00+00:00")
    _correction(conn, "cand-r1", "chinese2", session="s-new", at="2026-11-20T08:00:00+00:00", repeats=anchor)
    _correction(conn, "cand-r2", "chinese3", session="s-old", at="2026-11-21T08:00:00+00:00", repeats=anchor)
    conn.commit()
    conn.close()
    data = _run(ws, _chat_ask({}))                  # the model finds no entry for any of them
    got = {r["id"]: r["outcome"] for r in data["rows"]}
    assert got["cand-r1.unit"] == "送到仍犯"
    assert got["cand-r2.unit"] == "事先没有"


def test_an_entry_a_consolidation_replaced_still_counts_as_there_beforehand(cdf_env):
    """A consolidation writes one new entry (dated the day it ran) and moves the ones it
    replaced to an archive shard. Judged by the new entry alone, every earlier mistake of
    that kind read as "not in the brain"; any entry stating it that was there decides."""
    from core.ingestion.api import connect_rw
    from jobs.handlers import brain_mistake_audit as audit
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    (ws / ".context/EVOLUTION.md").write_text(
        "# Evolution\n\n## Corrections Captured\n\n### C200 | 2026-11-25 · Reply in the user's language\n"
        "- **Correction**: answer in the language of the last message.\n", encoding="utf-8")
    shard = ws / ".context/EVOLUTION-archive-2026-11.md"
    shard.write_text("# Evolution archive\n\n## Corrections Captured\n\n### C150 | 2026-11-03\n"
                     "- **Correction**: **Reply in Chinese** when the user writes Chinese.\n"
                     "<!-- cand:cand-0bd1.unit -->\n", encoding="utf-8")
    conn = connect_rw()
    _correction(conn, "cand-0bd1", "earlier", session="s0", at="2026-11-03T08:00:00+00:00")
    _correction(conn, "cand-l1", "language", session="s1", at="2026-11-20T08:00:00+00:00")
    _usage(conn, _anchor(ws, shard, "Reply in Chinese"), "2026-11-10T00:00:00+00:00")
    conn.commit()
    conn.close()
    data = _run(ws, _chat_ask({"language": ["user's language", "Reply in Chinese"]}))
    assert {r["id"]: r["outcome"] for r in data["rows"]}["cand-l1.unit"] == "送到仍犯"
    # archived and never recalled: it may still have been in the main file that day
    item = {"mode": "chat", "date": "2026-11-20"}
    assert audit._delivered(None, ws, item, {"store": "context_maybe", "anchor": None}) is None


def test_a_defect_only_in_the_new_code_is_not_counted_as_missing_knowledge(cdf_env):
    """A review finding like "the new function reads one key, not both" names a defect no
    earlier entry could have stated; counted as missing it made "improve what is written"
    look like the leak."""
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)

    def ask(prompt, schema):
        out = _ask(prompt, schema)
        for row in out.get("items") or []:
            row["knowable"] = row["id"] != "CF-6"
        return out
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=ask, now=NOW)
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert "CF-6" not in {r["id"] for r in data["rows"]}
    assert [r["id"] for r in data["new_code"]] == ["CF-6"]
    assert data["table"]["A"]["事先没有"] == 1       # CF-3 only
    assert "## 5. Defects only in the code written for that change" in Path(res["output_path"]).read_text(
        encoding="utf-8")


def _git(repo, *args, date="2026-11-01T12:00:00"):
    import os
    import subprocess
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, env=env)


def test_the_files_searched_are_the_prompt_builders_own_list():
    from jobs.handlers.brain_mistake_audit import _context_files
    whole, part = _context_files()
    assert {"SOUL.md", "AGENT.md", "STEERING.md", "MEMORY.md", "EVOLUTION.md"} <= set(whole)
    assert part == ["TIMELINE.md"]          # whole events chosen to fit a budget


def test_a_rule_in_a_governed_file_was_there_and_delivered(cdf_env):
    """SOUL / AGENT / STEERING are injected every turn, but the audit never searched them:
    a mistake against a rule in them read as "not in the brain" instead of "delivered and
    still made", the judgment problem. A file in git is dated by the version committed
    before the mistake; a decision the person stated first is counted apart, unless the
    records show an entry held it before."""
    from core.ingestion.api import connect_rw
    from jobs.handlers import brain_mistake_audit as audit
    audit._committed_text.cache_clear()
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    agent = ws / ".context/AGENT.md"
    agent.write_text("# Agent\n\n## Rules\n\n- **R1. Old rule** Reuse an existing mechanism before "
                     "adding one.\n", encoding="utf-8")
    _git(ws, "init", "-q")
    _git(ws, "add", ".context/AGENT.md")
    _git(ws, "commit", "-q", "-m", "rule", date="2026-11-10T12:00:00")
    agent.write_text(agent.read_text(encoding="utf-8") + "- **R9. Late rule** Look up the price "
                     "catalog first.\n", encoding="utf-8")
    _git(ws, "commit", "-q", "-am", "late", date="2026-11-25T12:00:00")
    conn = connect_rw()
    _correction(conn, "cand-a1", "reuse", session="s1", at="2026-11-20T08:00:00+00:00")
    _correction(conn, "cand-a2", "late", session="s2", at="2026-11-20T09:00:00+00:00")
    _correction(conn, "cand-a3", "reuse", session="s3", at="2026-11-21T08:00:00+00:00")
    _correction(conn, "cand-f1", "brainterm", session="s4", at="2026-11-21T09:00:00+00:00")
    conn.commit()
    conn.close()
    data = _run(ws, _chat_ask({"reuse": ["Old rule"], "late": ["Late rule"], "brainterm": ["nothing"]},
                              first={"cand-a3.unit": True, "cand-f1.unit": True}))
    got = {r["id"]: r["outcome"] for r in data["rows"]}
    assert got["cand-a1.unit"] == "送到仍犯"         # committed 11-10, injected every turn
    assert got["cand-a2.unit"] == "事先没有"         # committed 11-25, after the mistake
    assert got["cand-a3.unit"] == "送到仍犯"         # the records win over "first stated"
    assert [r["id"] for r in data["first_stated"]] == ["cand-f1.unit"]
    assert "cand-f1.unit" not in got


def test_a_repos_own_guidance_is_searched(cdf_env, tmp_path):
    """A pitfall in the governed repo's ``.swarmai/review.md`` was there; whether it reached
    the session or the experts no record says, so it is "cannot tell", not "missing"."""
    from core.ingestion.api import connect_rw
    from jobs.handlers import brain_mistake_audit as audit
    audit._committed_text.cache_clear()
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    repo = tmp_path / "repo"
    (repo / ".swarmai").mkdir(parents=True)
    (repo / ".swarmai/review.md").write_text(
        "# Review\n\n## Patterns\n\n- **Decompressed size cap** A body cap must count the bytes "
        "after decompression.\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "guide", date="2026-11-05T12:00:00")
    (ws / "Projects/P/bindings.yaml").write_text(
        f"governed_assets:\n  - kind: code-repo\n    name: repo\n    source_workspace: {repo}\n",
        encoding="utf-8")
    conn = connect_rw()
    _correction(conn, "cand-z1", "zipcap", session="s1", at="2026-11-20T08:00:00+00:00", project="P")
    conn.commit()
    conn.close()
    data = _run(ws, _chat_ask({"zipcap": ["Decompressed size cap"]}))
    assert {r["id"]: r["outcome"] for r in data["rows"]} == {"cand-z1.unit": "无法判断"}


def test_a_table_of_a_repos_guidance_is_searched_by_row(cdf_env, tmp_path):
    """The whole table of review patterns went into every model call (most of its cost):
    only the rows that fit the mistake do, each an entry of its own."""
    from core.ingestion.api import connect_rw
    from jobs.handlers import brain_mistake_audit as audit
    audit._committed_text.cache_clear()
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    repo = tmp_path / "repo"
    (repo / ".swarmai").mkdir(parents=True)
    filler = "\n".join(f"| RP{i} | **Other pattern {i}** | " + "unrelated words " * 60 + "|" for i in range(2, 60))
    (repo / ".swarmai/review.md").write_text(
        "# Review\n\n## Patterns\n\nIntro words.\n\n| # | Pattern | What |\n|---|---|---|\n"
        "| RP1 | **Decompressed size cap** | A body cap must count the bytes after decompression |\n"
        + filler + "\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "guide", date="2026-11-05T12:00:00")
    (ws / "Projects/P/bindings.yaml").write_text(
        f"governed_assets:\n  - kind: code-repo\n    name: repo\n    source_workspace: {repo}\n",
        encoding="utf-8")
    conn = connect_rw()
    _correction(conn, "cand-z1", "zipcap", session="s1", at="2026-11-20T08:00:00+00:00", project="P")
    conn.commit()
    conn.close()
    stub, sizes = _chat_ask({"zipcap": ["Decompressed size cap"]}), []

    def ask(prompt, schema):
        sizes.append(len(prompt))
        return stub(prompt, schema)
    data = _run(ws, ask)
    (row,) = data["rows"]
    assert row["outcome"] == "无法判断" and row["entry_head"].startswith("| RP1 |")
    assert max(sizes) < 12_000, "the rows that do not fit stay out"


def test_table_rows_keep_every_line_but_the_header():
    from jobs.handlers.brain_mistake_audit import _table_rows
    text = "## P\n\nintro\n| a | b |\n|---|:-:|\n| 1 | x |\n| 2 | y |\nafter"
    assert _table_rows(text) == ["| 1 | x |", "| 2 | y |", "## P\n\nintro\nafter"]
    assert _table_rows("no | table\nhere") == ["no | table\nhere"]
    blank = "|a|b|\n|---|---|\n|1|2|\n| | |\n|3|4|"
    assert _table_rows(blank) == ["|1|2|", "| | |", "|3|4|"], "a blank row is no header line"


def test_a_model_not_reached_ends_the_run_at_once(cdf_env, monkeypatch):
    """Every call after the first that could not reach the model would be thrown away with
    the report it could not end in."""
    from core.aws_account import NeedsLogin
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    from jobs.handlers import brain_mistake_audit as audit
    ws = _setup(cdf_env)
    calls, searched, find = [], [], audit._candidates
    monkeypatch.setattr(audit, "_candidates", lambda *a, **k: searched.append(1) or find(*a, **k))

    def ask(prompt, schema):
        calls.append(1)
        if "items" not in schema["properties"]:
            raise NeedsLogin("expired")
        return _ask(prompt, schema)
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=ask, now=NOW)
    assert res["status"] == "auth_failed" and len(calls) == 2 and len(searched) == 1
    assert res["error"].startswith("NeedsLogin") and res["unreached"] is True


def test_words_of_a_sign_in_in_an_error_are_no_sign_in_failure(cdf_env):
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    ws = _setup(cdf_env)

    def ask(prompt, schema):
        raise ValueError("max_tokens exceeded: security token budget expired")
    assert run_brain_mistake_audit({"workspace": str(ws)}, ask=ask, now=NOW)["status"] == "failed"


def test_an_entry_whose_write_record_is_gone_is_dated_by_git_or_by_the_oldest_record(cdf_env, tmp_path):
    """CDF keeps a write record for about a month: every older entry was "cannot tell", more
    than half of a month's mistakes."""
    from core.ingestion.api import connect_rw
    from jobs.handlers import brain_mistake_audit as audit
    audit._committed_text.cache_clear()
    conn = connect_rw()
    text = "- [pitfall] **Old lesson** Words. <!-- cand:cand-00aa.unit -->"
    loose = tmp_path / "loose.md"
    loose.write_text(text + "\n", encoding="utf-8")
    cand = {"text": text, "path": str(loose)}
    assert audit._before(conn, cand, "2026-11-20") is None, "no record of anything: nothing tells"
    conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,unit_id,target_path,step,created_at,updated_at) "
                 "VALUES ('w9','ingestion_unit','cand-00bb.unit','x','done','2026-11-10T00:00:00+00:00',"
                 "'2026-11-10T00:00:00+00:00')")
    assert audit._before(conn, cand, "2026-11-20") is True      # older than the oldest record
    assert audit._before(conn, cand, "2026-11-05") is None      # before the records: unknown
    repo = tmp_path / "ws"
    repo.mkdir()
    (repo / "T.md").write_text(text + "\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "x", date="2026-11-03T12:00:00")
    kept = {"text": text, "path": str(repo / "T.md")}
    assert audit._before(conn, kept, "2026-11-05") is True
    assert audit._before(conn, kept, "2026-11-02") is False
    recorded = {"text": text.replace("00aa", "00bb"), "path": str(repo / "T.md")}
    assert audit._before(conn, recorded, "2026-11-05") is False, "its record decides, not git"
    conn.close()


def test_a_rule_that_is_a_plain_paragraph_is_searched(cdf_env):
    """AGENT.md's rules are paragraphs ("**R7.** ..."), which the CDF's own cutter leaves
    out: three quarters of the file was never searched, and a rule in the prompt every turn
    read as missing or as not delivered."""
    from core.ingestion.api import connect_rw
    from jobs.handlers import brain_mistake_audit as audit
    audit._committed_text.cache_clear()
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    (ws / ".context/AGENT.md").write_text(
        "# Agent\n\n## Rules\n\n**R7. Post-task scan** A comment naming a changed mechanism is "
        "fixed in the same commit.\n\n**R8. Other** Unrelated.\n", encoding="utf-8")
    _git(ws, "init", "-q")
    _git(ws, "add", ".context/AGENT.md")
    _git(ws, "commit", "-q", "-m", "rule", date="2026-11-10T12:00:00")
    conn = connect_rw()
    _correction(conn, "cand-c1", "commentscan", session="s1", at="2026-11-20T08:00:00+00:00")
    conn.commit()
    conn.close()
    (row,) = _run(ws, _chat_ask({"commentscan": ["Post-task scan"]}))["rows"]
    assert row["outcome"] == "送到仍犯" and row["entry_head"].startswith("**R7.")
    assert row["query"] == "Post-task scan"         # what was searched with, to check a row


def test_a_dated_bullet_added_to_an_older_entry_has_its_own_date(cdf_env):
    """A correction folded into an older class entry was dated by that entry: the correction
    then read as already known, and delivered, before it was made."""
    from core.ingestion.api import connect_rw
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    (ws / ".context/EVOLUTION.md").write_text(
        "# Evolution\n\n## Corrections Captured\n\n### C93 | 2026-11-01 · Observe first\n"
        "- **Correction**: read the live source before asserting.\n"
        "- C220 (2026-11-20): Check the created object against a genuine one\n"
        "  before reporting success.\n"
        "- **More tells (2026-11-24)**: a guess about a metric.\n", encoding="utf-8")
    conn = connect_rw()
    for cid, title in (("cand-d1", "createdobject"), ("cand-d2", "livesource"), ("cand-d3", "guessmetric")):
        _correction(conn, cid, title, session=cid, at="2026-11-20T08:00:00+00:00")
    conn.commit()
    conn.close()
    seen = []
    stub = _chat_ask({"createdobject": ["C220"], "livesource": ["Observe first"],
                      "guessmetric": ["More tells"]})

    def ask(prompt, schema):
        seen.append(prompt)
        return stub(prompt, schema)
    rows = {r["id"]: r for r in _run(ws, ask)["rows"]}
    assert rows["cand-d1.unit"]["outcome"] == "事先没有"     # written the day of the mistake
    assert rows["cand-d2.unit"]["outcome"] == "送到仍犯"     # the entry itself: 11-01
    assert rows["cand-d3.unit"]["outcome"] == "事先没有"     # added 11-24
    assert any("C220 (2026-11-20): Check the created object against a genuine one\n  before reporting"
               in p for p in seen), "a bullet keeps its continuation lines"


def test_a_line_after_a_dated_bullet_stays_with_the_entry():
    from jobs.handlers.brain_mistake_audit import _dated_bullets
    text = "### E | 2026-11-01\n- C1 (2026-11-05): one\n  more\n- plain bullet\n  its own line\nend"
    assert _dated_bullets(text) == ["### E | 2026-11-01\n- plain bullet\n  its own line\nend",
                                    "- C1 (2026-11-05): one\n  more"]
    plain = "- [pitfall] **A lesson** with a date at its end. (2026-11-05)"
    assert _dated_bullets(plain) == [plain]


def test_an_entry_the_runs_own_documents_name_was_delivered(cdf_env):
    """The author found it with a search of their own while designing (``knowledge_checked``)
    or relied on it (``knowledge_refs``); only the handout was read, so it counted as not
    delivered."""
    from jobs.handlers import brain_mistake_audit as audit
    ws = _setup(cdf_env, knowledge_ids=["aaaaaaaa"])
    run = ws / "Projects/P/.artifacts/runs/run_x"
    (run / "artifacts/design_spec.json").write_text(json.dumps(
        {"knowledge_checked": [{"query": "q", "result_ids": ["bbbbbbbb"]}]}), encoding="utf-8")
    (run / "artifacts/requirements.json").write_text(json.dumps({"knowledge_refs": ["cccccccc"]}),
                                                     encoding="utf-8")
    item = {"mode": "pipeline", "run_dir": str(run), "date": "2026-11-20"}
    got = {i: audit._delivered(None, ws, item, {"id": i, "store": "ddd"})
           for i in ("aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd")}
    assert got == {"aaaaaaaa": True, "bbbbbbbb": True, "cccccccc": True, "dddddddd": False}
    (run / "artifacts/knowledge.md").unlink()
    assert audit._delivered(None, ws, item, {"id": "dddddddd", "store": "ddd"}) is None, "no handout kept"


def test_a_repeat_of_an_entry_withdrawn_since_is_searched_like_any_other(cdf_env):
    """Its anchor ("withdrawn:...") names no place, so it counted as not delivered, while the
    consolidation that withdrew it had put its knowledge in an entry in the prompt."""
    from core.ingestion.api import connect_rw
    ws = cdf_env["workspace"]
    _a_record_before_the_month()
    (ws / ".context/EVOLUTION.md").write_text(
        "# Evolution\n\n## Corrections Captured\n\n### C93 | 2026-11-01 · Observe first\n"
        "- **Correction**: read the live source before asserting.\n", encoding="utf-8")
    conn = connect_rw()
    for cid, title in (("cand-w1", "livesource"), ("cand-w2", "nothingmatches")):
        _correction(conn, cid, title, session=cid, at="2026-11-20T08:00:00+00:00",
                    repeats="withdrawn:user-redact:8b13")
    conn.commit()
    conn.close()
    data = _run(ws, _chat_ask({"livesource": ["Observe first"]},
                              first={"cand-w1.unit": True, "cand-w2.unit": True}))
    rows = {r["id"]: r for r in data["rows"]}
    assert rows["cand-w1.unit"]["outcome"] == "送到仍犯"
    assert rows["cand-w1.unit"]["entry_head"].startswith("### C93")
    # nothing states it now, but it was said before: not one "the person stated first"
    assert rows["cand-w2.unit"]["outcome"] == "事先没有" and not data["first_stated"]


def test_a_stale_entry_counts_without_being_one_that_would_have_helped(cdf_env):
    """An entry that says the opposite could not have prevented the mistake, so a model asked
    which entries would have leaves it out of ``matches``."""
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)

    def ask(prompt, schema):
        out = _ask(prompt, schema)
        if out.get("stale"):
            out["matches"] = []
        return out
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=ask, now=NOW)
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert {r["id"]: r["outcome"] for r in data["rows"]}["CF-4"] == "DDD 内容过时"


def test_a_report_says_when_the_earlier_one_counted_with_another_rule(cdf_env):
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import COUNTING, OUTCOMES, run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)
    out = ws / "Knowledge/JobResults"
    out.mkdir(parents=True, exist_ok=True)
    table = {c: {o: 0 for o in OUTCOMES} for c in "ABC"}
    october = out / "2026-10-brain-mistake-audit.json"
    for counting, said in ((None, True), (COUNTING, False)):
        october.write_text(json.dumps({"month": "2026-10", "table": table, "rows": [],
                                       **({"counting": counting} if counting else {})}), encoding="utf-8")
        res = run_brain_mistake_audit({"workspace": str(ws)}, ask=_ask, now=NOW)
        assert ("not comparable" in Path(res["output_path"]).read_text(encoding="utf-8")) is said
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert data["counting"] == COUNTING


def test_a_mistake_whose_words_are_gone_is_unjudged(cdf_env):
    """An older audit kept a long claim as the digest of a file since deleted; the model was
    asked about the digest, and found an entry about digests that "would have prevented" it."""
    from core.ingestion.api import connect_rw
    from jobs.handlers.brain_mistake_audit import run_brain_mistake_audit
    connect_rw().close()
    ws = _setup(cdf_env)
    path = ws / "Projects/P/.artifacts/runs/run_x/run_audit.json"
    audit = json.loads(path.read_text())
    audit["details"]["findings"].append({"canonical_id": "CF-9", "claim": {"blob": "7501b7"}})
    path.write_text(json.dumps(audit))
    asked = []

    def ask(prompt, schema):
        asked.append(prompt)
        return _ask(prompt, schema)
    res = run_brain_mistake_audit({"workspace": str(ws)}, ask=ask, now=NOW)
    data = json.loads(Path(res["output_path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert data["unjudged"] == 1 and "CF-9" not in {r["id"] for r in data["rows"]}
    assert not any("CF-9" in p for p in asked)
