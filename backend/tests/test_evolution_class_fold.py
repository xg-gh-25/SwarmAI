"""EVOLUTION grows by class, not by block (design docs/design/2026-11-30-every-turn-weight.md
§1.3 ① ② ③, invariants I1-I7 of §1.4).

Questions:
- I1: does a declaration copied with the listing's path or marks resolve (for same / adds /
  repeats and for overrides, by one rule); does the right id with another first line stay
  not_found; is an entry with an empty or short first line never matched by any
  declaration; does a class entry still resolve by its old id and its whole heading after
  a fold changed its id; is the copyable line free of decoration?
- I2: does an ``adds`` to a class entry add only one line and one number to EVOLUTION.md,
  keep the unit verbatim in the month's archive shard, and stay findable there?
- I3: after a crash between the archive and the target step, does recovery leave the unit
  once in each file?
- I4: is the next number above every number in the shards and the Holds lines?
- I5: does withdrawing a folded unit remove only its line and number, and mark its shard
  entry withdrawn?
- I6: is a unit resting on less than its class entry written as its own block?
- I7: is a unit whose target is no class entry written byte for byte as before?
- ③: does the review's prompt ask for adds / same / repeats for an existing class?
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from tests.test_cdf_refactor import SAID, _cog, _row, user_check_agrees  # noqa: F401
from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401  (fixture)

CLASS_CAND = "cand-aaaaaaaaaaaaaaaaaaaaaaaa.unit"
PLAIN_CAND = "cand-bbbbbbbbbbbbbbbbbbbbbbbb.unit"
UNIT = "cand-dddddddddddddddddddddddd.unit"
SECTION = "Corrections Captured"
EVOLUTION = ".context/EVOLUTION.md"
CLASS_ANCHOR = f"{EVOLUTION}#{SECTION}#cand:{CLASS_CAND}"
PLAIN_ANCHOR = f"{EVOLUTION}#{SECTION}#cand:{PLAIN_CAND}"
UNIT_ANCHOR = f"{EVOLUTION}#{SECTION}#cand:{UNIT}"
CLASS_HEAD = "### C081 | 2026-10-31 · Reply in the user's language"
TITLE = "Keep replying in the user's language after a continuation prompt"
WHAT = ("After an automatic English continuation prompt I wrote the delivery report in English "
        "although the user had been writing in Chinese.")

EVOLUTION_TEXT = f"""# Evolution

## {SECTION}

{CLASS_HEAD}
- **Correction**: **Reply in the language of the user's last message** A mixed message is a Chinese message. **Holds:** C079, C081.
<!-- cand:{CLASS_CAND} -->

### C090 | 2026-10-31
- **Correction**: **Two review rounds, then stop** A fifth round is not a fix.
<!-- cand:{PLAIN_CAND} -->

## Competence Learned

### K003 | 2026-10-30
- **Competence**: **Read the live source** before asserting.
<!-- cand:cand-cccccccccccccccccccccccc.unit -->
"""


def _today() -> str:
    from core.ingestion import writer
    return writer._now().date().isoformat()


def _shard(ws: Path) -> Path:
    from core.ingestion import writer
    return ws / ".context" / f"EVOLUTION-archive-{writer._now().strftime('%Y-%m')}.md"


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A workspace with one class entry (C081, Holds C079 and C081) and one plain block
    (C090), and the CDF store with the current schema."""
    data, ws = tmp_path / "data", tmp_path / "SwarmWS"
    data.mkdir()
    (ws / ".context").mkdir(parents=True)
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    (ws / ".context" / "EVOLUTION.md").write_text(EVOLUTION_TEXT, encoding="utf-8")
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.row_factory = sqlite3.Row
    conn.execute("INSERT OR REPLACE INTO ingestion_owner(id,epoch,pid,started_at) VALUES (1,1,?,?)",
                 (os.getpid(), "2026-11-30T00:00:00+00:00"))
    conn.execute(
        """INSERT INTO ingestion_inbox
        (id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,
         envelope,project_snapshot,created_at)
        VALUES ('candidate','idem','S7','ref','session','{}','v2','hash','{}','{}',?)""",
        ("2026-11-30T00:00:00+00:00",))
    conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                 (CLASS_CAND, "user", "2026-10-31T00:00:00+00:00"))
    conn.commit()
    yield {"ws": ws, "conn": conn, "evolution": ws / ".context" / "EVOLUTION.md"}
    conn.close()


def _unit_row(conn, unit_id: str = UNIT, *, title: str = TITLE, what: str = WHAT):
    conn.execute(
        "INSERT INTO ingestion_units (unit_id,candidate_id,claim_group,state,owner_epoch,updated_at) "
        "VALUES (?,?,?,?,1,?)",
        (unit_id, "candidate", json.dumps({"kind": "cognition", "type": "correction",
                                           "title": title, "what": what}),
         "judged", "2026-11-30T00:00:00+00:00"))
    conn.commit()
    return conn.execute("SELECT * FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()


def _decision(unit_id: str = UNIT, *, fold: str | None = CLASS_ANCHOR, adds: str = CLASS_ANCHOR,
              basis: str = "user") -> dict:
    vector = {"basis": basis,
              "relation_hints": [{"predicate": "derived_from", "object_anchor": adds}]}
    if fold:
        vector["fold"] = fold
    return {"unit_id": unit_id, "decision": "write", "action": "add", "reason": "adds",
            "destination": {"store": "EVOLUTION", "relative_path": EVOLUTION, "section": SECTION},
            "card1": {"entry_type": "correction", "claims": [TITLE], "agent_kind": "correction"},
            "version_vector": vector}


def _folded_text(number: int = 91) -> str:
    """EVOLUTION_TEXT after the unit is folded into C081 as C<number>."""
    line = f"- C{number:03d} ({_today()}): {TITLE} <!-- cand:{UNIT} -->"
    return EVOLUTION_TEXT.replace(
        "**Holds:** C079, C081.", f"**Holds:** C079, C081, C{number:03d}.").replace(
        f"<!-- cand:{CLASS_CAND} -->", f"{line}\n<!-- cand:{CLASS_CAND} -->")


def _block(number: int = 91) -> str:
    """The unit's block in today's format (writer._render_block, EVOLUTION)."""
    return (f"### C{number:03d} | {_today()}\n- **Correction**: **{TITLE}** {WHAT}\n"
            f"<!-- cand:{UNIT} -->")


# ── I1: resolve ──────────────────────────────────────────────────────────────

def _entry(text: str, *, path: str = ".context/MEMORY.md", section: str = "Guidelines", ident: str = "x"):
    from core.ddd_entry_lifecycle import unit_id
    from core.ingestion.relations_v2 import Entry
    return Entry(unit_id(text), f"{path}#{section}#{ident}", path, section, text)


SUFFIXES = ["  (.context/MEMORY.md)", " (this session)", " (open gap)",
            "  (.context/MEMORY.md) (this session) (open gap)"]


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_i1_suffixed_declarations_resolve(suffix):
    from core.ingestion.relations_v2 import resolve
    entry = _entry("- [guideline] **Verify current state before editing** always, every file.")
    other = _entry("- [guideline] **Ask before deleting a branch** never assume.", ident="y")
    got, why = resolve(f"{entry.id} | {entry.head}{suffix}", [other, entry])
    assert (got, why) == (entry, "")


_OLD = ("- [decision] **Open a Hive session in the browser** The Hive session opens in a browser "
        "tab. **Why:** simplest. <!-- cand:cand-0123456789abcdef01234567.unit -->\n")


@pytest.mark.parametrize("suffix", ["  (Projects/P/2-understanding/PROJECT.md)", " (this session)"])
def test_i1_suffixed_overrides_declaration_resolves(cdf_env, suffix):
    """overrides.check matches a declared first line by the same rule as resolve."""
    from core import addressing
    from core.ingestion import overrides
    from core.ingestion.api import connect_rw
    path = cdf_env["workspace"] / "Projects/P/2-understanding/PROJECT.md"
    path.write_text("# Project\n\n## Recent Decisions\n\n" + _OLD, encoding="utf-8")
    uid = next(u.id for u in addressing.ddd_units("P").units if "browser" in u.text)
    head = _OLD.split(" <!--")[0]                    # the first line as the listing shows it
    ref = f"{uid} | {head}{suffix}"
    conn = connect_rw()
    try:
        got = overrides.check(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                              declared=[ref], new_root_ids=(), cited_external=False, home="P")
    finally:
        conn.close()
    assert (got.targets, got.refused) == ([
        "Projects/P/2-understanding/PROJECT.md#Recent Decisions#cand:cand-0123456789abcdef01234567.unit"], [])


def test_i1_right_id_wrong_head_not_found():
    from core.ingestion.relations_v2 import resolve
    entry = _entry("- [guideline] **Verify current state before editing** always, every file.")
    assert resolve(f"{entry.id} | - [guideline] **Ask before deleting a branch**", [entry]) == (None, "not_found")


@pytest.mark.parametrize("text", ["", "<!-- cand:cand-1.unit -->", "- ok"])
def test_i1_short_head_entry_never_matched(text):
    from core.ingestion.relations_v2 import resolve
    short = _entry(text, path=".context/EVOLUTION.md", section="withdrawn:withdrawn")
    declared = f"{short.id} | {short.head} and then any first line long enough to pass"
    assert resolve(declared, [short])[0] is None


def test_i1_class_resolves_by_old_id_after_fold():
    from core.ingestion.relations_v2 import resolve
    path, ident = EVOLUTION, f"cand:{CLASS_CAND}"
    before = (f"{CLASS_HEAD}\n- **Correction**: **Reply in the language** a mixed message. "
              f"**Holds:** C079, C081.\n<!-- cand:{CLASS_CAND} -->")
    after = before.replace("C081.\n", "C081, C091.\n- C091 (2026-11-30): Keep replying <!-- cand:x -->\n")
    old, new = _entry(before, path=path, section=SECTION, ident=ident), \
        _entry(after, path=path, section=SECTION, ident=ident)
    assert old.id != new.id                          # a fold changes the content id
    got, why = resolve(f"{old.id} | {CLASS_HEAD}", [new])
    assert (got, why) == (new, "")
    # a block without a Holds line is matched by its id, never by its heading alone
    plain_before = "### C090 | 2026-10-31 · Two review rounds\n- **Correction**: a fifth round."
    plain = _entry(plain_before + " More.", path=path, section=SECTION, ident="cand:p")
    assert resolve(f"{_entry(plain_before).id} | ### C090 | 2026-10-31 · Two review rounds",
                   [plain]) == (None, "not_found")
    # nor an entry elsewhere that merely says "**Holds:**"
    other = _entry(after, path=".context/MEMORY.md", section="Guidelines", ident=ident)
    assert resolve(f"{old.id} | {CLASS_HEAD}", [other]) == (None, "not_found")


def test_i1_listing_keeps_decoration_off_copyable_line():
    from core.ingestion.sources import s7_review
    entry = _entry("- [guideline] **Verify current state before editing** first.\n  always, every file.",
                   ident="cand:m1")
    unit = type("U", (), {"kind": "cognition", "type": "correction", "title": "t", "what": "w"})()
    lines = s7_review.relation_prompt([unit], [[entry]], {entry.anchor}).splitlines()
    i = lines.index(f"- {entry.shown()}")                 # the line a declaration copies, alone
    assert lines[i + 1].strip() == f"({entry.path}) (this session)"
    assert lines[i + 2].strip() == "always, every file."


# ── I2-I5, I7: the writer ───────────────────────────────────────────────────

def test_i2_adds_to_class_folds_and_archives_verbatim(env):
    from core import cognition
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    assert apply_unit(_decision(), _unit_row(conn), conn) == "done"
    assert env["evolution"].read_text(encoding="utf-8") == _folded_text()
    shard = _shard(env["ws"]).read_text(encoding="utf-8")
    assert shard.count(_block()) == 1
    hits = cognition.find_store("evolution", "continuation prompt delivery report English").units
    assert any(UNIT in u.text and u.path.endswith(_shard(env["ws"]).name) for u in hits)
    # one op per unit; the adds is recorded and no relation was skipped
    assert conn.execute("SELECT COUNT(*) FROM ingestion_writes WHERE unit_id=?", (UNIT,)).fetchone()[0] == 1
    rel = conn.execute("SELECT subject_anchor, predicate, object_anchor FROM ingestion_relations").fetchall()
    assert [tuple(r) for r in rel] == [(UNIT_ANCHOR, "derived_from", CLASS_ANCHOR)]
    assert conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind='relation_skipped'").fetchone()[0] == 0


def test_i3_crash_between_archive_and_target_recovers_once(env, monkeypatch):
    from core.ingestion import writer
    conn = env["conn"]
    real = writer.get_materializer()

    class Dies:
        def __getattr__(self, name):
            return getattr(real, name)

        def write_bytes(self, path, data, *, op_id):
            if Path(path).name == "EVOLUTION.md":
                raise OSError("process died")
            return real.write_bytes(path, data, op_id=op_id)

    monkeypatch.setattr(writer, "get_materializer", lambda: Dies())
    with pytest.raises(OSError):
        writer.apply_unit(_decision(), _unit_row(conn), conn)
    assert UNIT in _shard(env["ws"]).read_text(encoding="utf-8")
    assert env["evolution"].read_text(encoding="utf-8") == EVOLUTION_TEXT
    monkeypatch.setattr(writer, "get_materializer", lambda: real)
    counts = writer.recover(conn)
    assert counts["recovered"] == 1
    assert env["evolution"].read_text(encoding="utf-8") == _folded_text()
    assert _shard(env["ws"]).read_text(encoding="utf-8").count(f"cand:{UNIT}") == 1
    assert conn.execute("SELECT state FROM ingestion_units WHERE unit_id=?", (UNIT,)).fetchone()[0] == "written"


def test_i4_next_number_beyond_shards_and_holds(env):
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    (env["ws"] / ".context" / "EVOLUTION-archive-2026-08.md").write_text(
        "# EVOLUTION Archive\n\n## Corrections Captured\n\n### C150 | 2026-08-01\n- **Correction**: old.\n",
        encoding="utf-8")
    env["evolution"].write_text(EVOLUTION_TEXT.replace("**Holds:** C079, C081.", "**Holds:** C079, C081, C160."),
                                encoding="utf-8")
    # a new block (no fold) and a fold both take the number after every one recorded
    assert apply_unit(_decision(fold=None, adds=PLAIN_ANCHOR), _unit_row(conn), conn) == "done"
    assert f"### C161 | {_today()}" in env["evolution"].read_text(encoding="utf-8")
    second = "cand-eeeeeeeeeeeeeeeeeeeeeeee.unit"
    assert apply_unit(_decision(second), _unit_row(conn, second, title="Another one",
                                                   what="Answered in English again."), conn) == "done"
    assert "**Holds:** C079, C081, C160, C162." in env["evolution"].read_text(encoding="utf-8")


def test_i5_withdraw_folded_unit_removes_only_its_line(env):
    from core.ingestion import governed_edit, withdrawn
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    assert apply_unit(_decision(), _unit_row(conn), conn) == "done"
    governed_edit.withdraw(UNIT_ANCHOR, "not a language slip", actor="user", status="withdrawn")
    assert env["evolution"].read_text(encoding="utf-8") == EVOLUTION_TEXT
    # its text leaves the shard too (recall and Brain sync read it); its number stays
    shard = _shard(env["ws"]).read_text(encoding="utf-8")
    assert f"cand:{UNIT}" not in shard and WHAT not in shard and TITLE not in shard
    assert f"### C091 | withdrawn {_today()}" in shard
    from core import cognition
    hits = cognition.find_store("evolution", "continuation prompt delivery report English").units
    assert not any("continuation prompt" in u.text for u in hits)
    (record,) = withdrawn.records(conn)
    assert record.status == "withdrawn" and WHAT in record.text   # a restatement is refused later
    from core.ingestion.writer import _evolution_shards, _next_evolution_id, _withdrawn_evolution_texts
    assert _next_evolution_id(EVOLUTION_TEXT, SECTION, "C", _withdrawn_evolution_texts(),
                              _evolution_shards(env["evolution"])) == 92


def test_a_folded_unit_said_again_is_not_folded_again(judged, tmp_path, monkeypatch):
    """Its text is only in the shard: the restatement check reads it there."""
    from core.ingestion import pipeline_v2
    seen = []
    monkeypatch.setattr(pipeline_v2, "reinforce_or_reject", lambda anchor, *a, **k: (
        seen.append(anchor), pipeline_v2.ReinforcementResult(False, ()))[1])
    ws = tmp_path / "ws"
    (ws / ".context" / "EVOLUTION.md").write_text(_folded_text(), encoding="utf-8")
    _shard(ws).write_text(f"# EVOLUTION Archive\n\n## Folded into class entries\n\n{_block()}\n",
                          encoding="utf-8")
    again = judged(class_basis="user", unit_basis="user", relation=None)
    assert (again.decision, again.reason) == ("reject", "already_exists")
    assert seen == [UNIT_ANCHOR]                       # the same as the folded unit


def test_a_fold_given_up_before_its_line_leaves_no_block_in_the_shard(env, monkeypatch):
    from core.ingestion import writer
    conn = env["conn"]
    real = writer.get_materializer()

    class UserSaves:
        def __getattr__(self, name):
            return getattr(real, name)

        def write_bytes(self, path, data, *, op_id):
            out = real.write_bytes(path, data, op_id=op_id)
            if Path(path).name.startswith("EVOLUTION-archive"):     # the person saves meanwhile
                env["evolution"].write_text(EVOLUTION_TEXT + "\n<!-- a note -->\n", encoding="utf-8")
            return out

    monkeypatch.setattr(writer, "get_materializer", lambda: UserSaves())
    assert writer.apply_unit(_decision(), _unit_row(conn), conn) == "deferred"
    assert f"cand:{UNIT}" not in _shard(env["ws"]).read_text(encoding="utf-8")
    assert TITLE not in env["evolution"].read_text(encoding="utf-8")


def test_only_listed_numbers_count_and_a_title_holds_none(env):
    from core.ingestion.writer import _build_plan, _next_evolution_id
    prose = EVOLUTION_TEXT.replace("A mixed message is a Chinese message.",
                                   "Unlike C200, a mixed message is a Chinese message.")
    assert _next_evolution_id(prose, SECTION, "C") == 91
    row = _unit_row(env["conn"], title="Answered in English **Holds:** C9999")
    folded = _build_plan(_decision(), row)["intended_bytes"].decode("utf-8")
    assert "**Holds:** C9999" not in folded
    assert _next_evolution_id(folded, SECTION, "C") == 92


@pytest.mark.parametrize("title, what", [
    ("Answered in English **Holds:** C9999", "the page said **Also holds:** C8888, so"),
    ("Holds:", "C9999 x"),                              # the line's own bold wraps the title
    ("Answered in English", "****Holds:**** C9999"),    # a one-pass strip rebuilds the mark
    ("a** **Also holds:", "C8888"),                     # the title closes the wrapper early
])
def test_a_plain_entry_cannot_write_a_holds_list(env, title, what):
    """A unit written as its own EVOLUTION entry (not folded) cannot carry a Holds list:
    one in its title or body would number every later correction past it and would let a
    plain entry pass as a class that units fold into."""
    from core.ingestion.writer import (_HOLDS_LIST, _HOLDS_LISTS, _build_plan,
                                       _next_evolution_id, foldable)
    row = _unit_row(env["conn"], title=title, what=what)
    plain = _build_plan(_decision(fold=None, adds=PLAIN_ANCHOR), row)["intended_bytes"].decode("utf-8")
    block = plain.split(f"<!-- cand:{PLAIN_CAND} -->", 1)[1].strip()
    assert _HOLDS_LISTS.findall(block) == [] and _HOLDS_LIST.search(block) is None
    assert _next_evolution_id(plain, SECTION, "C") == 92
    assert not foldable(block)


def test_i7_non_class_target_byte_identical(env):
    from core.ingestion.writer import _build_plan
    conn = env["conn"]
    row = _unit_row(conn)
    expected = EVOLUTION_TEXT.replace(
        f"<!-- cand:{PLAIN_CAND} -->\n", f"<!-- cand:{PLAIN_CAND} -->\n\n{_block()}\n")
    plain = _build_plan(_decision(fold=None, adds=PLAIN_ANCHOR), row)
    marked = _build_plan(_decision(fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR), row)   # not a class
    assert plain["intended_bytes"].decode("utf-8") == expected
    assert marked["intended_bytes"] == plain["intended_bytes"] and not marked["archive_path"]
    # the same unit to the class entry is folded: the target decides, nothing else
    assert _build_plan(_decision(), row)["intended_bytes"].decode("utf-8") == _folded_text()


# ── I6 and the decision: pipeline_v2 ────────────────────────────────────────

@pytest.fixture
def judged(tmp_path, monkeypatch):
    """run_unit_v2 over a workspace holding EVOLUTION_TEXT, with the class entry's basis
    set by the test."""
    from core.ingestion import pipeline_v2, relations_v2
    from tests.test_cdf_refactor import _ws
    (tmp_path / "ws").mkdir()
    ws = _ws(tmp_path / "ws")
    (ws / ".context" / "EVOLUTION.md").write_text(EVOLUTION_TEXT, encoding="utf-8")
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    from core.ingestion.store import connect_rw
    connect_rw().close()
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: [SAID])
    entries = {e.anchor: e for e in relations_v2.pool(ws, None)}

    def run(*, class_basis: str, unit_basis: str, target: str = CLASS_ANCHOR, relation: str | None = "adds"):
        conn = connect_rw()
        conn.execute("INSERT OR REPLACE INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                     (CLASS_CAND, class_basis, "t"))
        conn.commit()
        conn.close()
        entry = entries[target]
        words = {"user_quote": "verify first, always"} if unit_basis == "user" else {"user_quote": None}
        unit = _cog(scope="agent", type="correction", title=TITLE, what=WHAT,
                    **({relation: f"{entry.id} | {entry.head}"} if relation else {}), **words)
        row = _row(unit, strength="user_explicit" if unit_basis == "user" else "measured",
                   cited_external=False, read_external=False)
        return pipeline_v2.run_unit_v2(row, ws)
    return run


def test_i6_weaker_basis_not_folded(judged):
    weaker = judged(class_basis="user", unit_basis="measured")
    assert weaker.decision == "write" and weaker.version_vector["basis"] == "measured"
    assert "fold" not in weaker.version_vector                     # its own block, as today
    assert judged(class_basis="measured", unit_basis="measured").version_vector.get("fold") == CLASS_ANCHOR
    assert judged(class_basis="user", unit_basis="user").version_vector.get("fold") == CLASS_ANCHOR


class _QueryFails:
    def execute(self, *a, **k):
        raise sqlite3.OperationalError("no such table: unit_basis")

    def close(self):
        pass


def _store_cannot_open():
    raise sqlite3.OperationalError("unable to open database file")


@pytest.mark.parametrize("connect", [_store_cannot_open, _QueryFails], ids=["open_fails", "query_fails"])
def test_class_basis_logs_an_unreadable_store(monkeypatch, caplog, connect):
    """A store that cannot be opened or read counts as the strongest basis, ``user``
    (nothing is folded on a guess), and says so in the log: the failure is not swallowed."""
    import logging

    from core.ingestion import api, pipeline_v2

    monkeypatch.setattr(api, "connect_ro", connect)
    with caplog.at_level(logging.WARNING, logger=pipeline_v2.logger.name):
        assert pipeline_v2._class_basis("EVOLUTION.md#cand:abc") == "user"
    logged = [r for r in caplog.records if r.levelno == logging.WARNING and r.name == pipeline_v2.logger.name]
    assert logged and "EVOLUTION.md#cand:abc" in logged[0].getMessage()
    assert logged[0].exc_info and logged[0].exc_info[0] is sqlite3.OperationalError


def test_i7_adds_to_a_plain_block_is_not_folded(judged):
    plain = judged(class_basis="user", unit_basis="user", target=PLAIN_ANCHOR)
    assert plain.decision == "write" and "fold" not in plain.version_vector
    assert judged(class_basis="user", unit_basis="user").version_vector.get("fold") == CLASS_ANCHOR


# ── ③: the review's prompt ──────────────────────────────────────────────────

def test_prompt_asks_adds_same_repeats_for_existing_class():
    from core.ingestion.sources import s7_review
    unit = type("U", (), {"kind": "cognition", "type": "correction", "title": "t", "what": "w"})()
    text = " ".join(s7_review.relation_prompt([unit], [[]]).split())
    assert '"adds" to it when it says something more' in text
    assert '"same" when it says nothing more' in text
    assert "a mistake made again also declares repeats" in text
    assert "declare overrides only when the entry's rule itself is wrong" in text
    assert "the whole current statement of that kind that overrides the entry" not in text
