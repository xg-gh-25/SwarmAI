"""Tests for the DDD Brain Hub read-only router (GET /api/ddd/brains[/{name}]).

Methodology: integration tests against a REAL on-disk workspace (no mocks of
parse_entries / git / ddd_paths) — the Brain Hub projects real cognitive state, so
the tests assert against real files, a real `git` repo and a real parse. The
workspace is a HERMETIC one built per test in tmp (`hermetic_workspace`), not the
developer's live ~/.swarm-ai/SwarmWS: conftest re-roots every test's app-data dir
off production, so a test that silently depended on the live tree saw an EMPTY
Projects/ and went red on every machine, and on CI it never had data to begin
with. A fixture also makes the asserted facts (2 brains, exactly one brain with a
code_intel.db) deterministic instead of whatever
the live workspace happened to contain.

Key invariants under test:
  - AC1: brains list returns every real DDD project with live health signals
    (pending = Need-You items, liveRun = git dirty, last_change = relative
    time) — NO stored metric, computed live. There is no sinking count: nothing in
    a main file decays (design 2026-10-30-brain-driven §2.3).
  - AC2: brain detail returns the six sections (via ddd_paths SSOT) with real
    member files; ② canonical docs carry per-entry entry_type + section that
    MATCH a direct parse_entries() call (no fabricated data).
  - ⑤/⑥ are enumerated as single well-known files (bindings.yaml / REFRESHER.md),
    NEVER by iterdir-ing the project root (Gate-1 revision).
  - No recall-heat / ref_count number is emitted anywhere (ref_count is dead).
"""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from routers.ddd_brain import router

    app = FastAPI()
    app.include_router(router, prefix="/api/ddd")
    return TestClient(app)


from tests._brain_workspace import hermetic_workspace  # noqa: E402,F401 — pytest fixture



def _journal(rows):
    """Write rows (project, created_at[, op_kind, step]) into a fresh CDF journal under the
    test's SWARM_DATA_DIR (set by the autouse conftest fixture)."""
    import uuid
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    try:
        for row in rows:
            project, at = row[0], row[1]
            op_kind = row[2] if len(row) > 2 else "ingestion_unit"
            step = row[3] if len(row) > 3 else "done"
            conn.execute(
                "INSERT INTO ingestion_writes(op_id, op_kind, target_path, step, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, op_kind, f"Projects/{project}/2-understanding/TECH.md", step, at, at))
    finally:
        conn.close()

class TestLifecycleStageOrdering:
    """M3: REVIEW (pending human decision) must dominate DISTRIBUTE.

    A brain that has already distributed AND accrued new pending proposals must
    surface REVIEW — the frontend renders lifecycleStage as a linear stepper with
    DISTRIBUTE terminal, so DISTRIBUTE-first would light the bar fully green and
    HIDE the un-reviewed work.
    """

    def test_pending_dominates_distribute_output(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m
        # A brain that HAS a distribute output AND HAS pending proposals.
        monkeypatch.setattr(m, "_has_distribute_output", lambda pd: True)
        monkeypatch.setattr(m, "_entry_count", lambda pd: 5)
        stage = m._lifecycle_stage(tmp_path, present={}, pending=2)
        assert stage == "REVIEW", (
            "pending>0 must yield REVIEW even when a distribute output exists — "
            "else the stepper hides the un-reviewed queue behind a terminal DISTRIBUTE"
        )

    def test_distribute_when_no_pending(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m
        monkeypatch.setattr(m, "_has_distribute_output", lambda pd: True)
        monkeypatch.setattr(m, "_entry_count", lambda pd: 5)
        assert m._lifecycle_stage(tmp_path, present={}, pending=0) == "DISTRIBUTE"

    def test_grow_and_create_fallthrough_unchanged(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m
        monkeypatch.setattr(m, "_has_distribute_output", lambda pd: False)
        monkeypatch.setattr(m, "_entry_count", lambda pd: 3)
        assert m._lifecycle_stage(tmp_path, present={}, pending=0) == "GROW"
        monkeypatch.setattr(m, "_entry_count", lambda pd: 0)
        assert m._lifecycle_stage(tmp_path, present={}, pending=0) == "CREATE"


class TestSourceChangedSinceTristate:
    """F2: source_changed_since is None (freshness-unknown) when the output is uncommitted."""

    def test_uncommitted_output_is_none_not_false(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m

        pd = tmp_path / "Proj"
        out = pd / ".artifacts" / "distribute"
        out.mkdir(parents=True)
        (pd / "aim.json").write_text('{"distribution": {"targets": ["open-plugin"], "visibility": "internal"}}')
        monkeypatch.setattr(m, "_distribute_output_dir", lambda p: out)
        # output NOT committed → _output_is_committed False → tristate None
        monkeypatch.setattr(m, "_output_is_committed", lambda p, o: False)
        d = m._distribution_state(pd)
        assert d["has_output"] is True
        assert d["source_changed_since"] is None, "uncommitted output must be freshness-UNKNOWN (None), never a confident False"

    def test_committed_output_content_newer_is_true(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        out = pd / ".artifacts" / "distribute"
        out.mkdir(parents=True)
        (pd / "aim.json").write_text('{"distribution": {"targets": ["open-plugin"], "visibility": "internal"}}')
        monkeypatch.setattr(m, "_distribute_output_dir", lambda p: out)
        monkeypatch.setattr(m, "_output_is_committed", lambda p, o: True)
        monkeypatch.setattr(m, "_content_changed_since_output", lambda p, o: True)
        d = m._distribution_state(pd)
        assert d["source_changed_since"] is True

    def test_committed_output_no_content_commit_is_false(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        out = pd / ".artifacts" / "distribute"
        out.mkdir(parents=True)
        (pd / "aim.json").write_text('{"distribution": {"targets": ["open-plugin"], "visibility": "internal"}}')
        monkeypatch.setattr(m, "_distribute_output_dir", lambda p: out)
        monkeypatch.setattr(m, "_output_is_committed", lambda p, o: True)
        monkeypatch.setattr(m, "_content_changed_since_output", lambda p, o: False)
        d = m._distribution_state(pd)
        assert d["source_changed_since"] is False


class TestDocstringHonesty:
    """H1: the module docstring must not falsely claim pure-read / two endpoints."""

    def test_docstring_names_the_knowledge_view_and_no_git_review(self):
        import routers.ddd_brain as m
        doc = m.__doc__ or ""
        assert "/knowledge" in doc and "/review " not in doc
        assert not any(r.path.endswith(("/review", "/review/approve", "/review/reject"))
                       for r in m.router.routes)


@pytest.mark.usefixtures("hermetic_workspace")
class TestBrainsList:
    """GET /api/ddd/brains — Gallery data (AC1)."""

    def test_lists_all_real_projects(self, client):
        resp = client.get("/api/ddd/brains")
        assert resp.status_code == 200
        data = resp.json()
        assert "brains" in data
        names = {b["name"] for b in data["brains"]}
        # SwarmAI is the non-deletable default project — MUST be present.
        assert "SwarmAI" in names
        # Every DDD project in the workspace is listed (the fixture has two).
        assert names == {"SwarmAI", "Other"}

    def test_each_brain_has_live_health_and_sections(self, client):
        resp = client.get("/api/ddd/brains")
        brains = {b["name"]: b for b in resp.json()["brains"]}
        sw = brains["SwarmAI"]

        # six-section presence map — SwarmAI has ② docs + ④ capabilities.
        sp = sw["sectionsPresent"]
        assert set(sp.keys()) == {
            "identity", "knowledge", "gates",
            "capabilities", "delivery", "refresher",
        }
        assert sp["identity"] is True       # AGENTS.md exists at root
        assert sp["knowledge"] is True      # 2-understanding/ docs exist

        # live health signals present + correctly typed.
        h = sw["health"]
        assert isinstance(h["pending"], int) and h["pending"] >= 0
        assert isinstance(h["liveRun"], bool)
        assert isinstance(h["lastChangeRelative"], str)

        # lifecycle stage is one of the four canonical stages.
        assert sw["lifecycleStage"] in {"CREATE", "GROW", "REVIEW", "DISTRIBUTE"}

    def test_collect_called_once_not_per_project(self, client, monkeypatch):
        """AC6 perf root-fix: GET /ddd/brains must aggregate the attention channel
        ONCE (collect(ws)) and partition by brain — NOT call collect(brain=X) once
        per project. The old path (_pending_count → collect(brain=name) per project)
        full-scanned the workspace N times (measured 4.67s × 7 = the 7s stall).

        We count invocations of attention_authority.collect during a single
        GET /ddd/brains. With ≥2 real projects, a per-project implementation would
        call it ≥2 times; the fixed implementation calls it exactly ONCE."""
        import core.attention_authority as aa

        calls = {"n": 0}
        real_collect = aa.collect

        def counting_collect(*args, **kwargs):
            calls["n"] += 1
            return real_collect(*args, **kwargs)

        # Patch BOTH the source module and the ddd_brain-local reference paths.
        monkeypatch.setattr(aa, "collect", counting_collect)
        monkeypatch.setattr(aa, "_LAST_COUNTS", None)

        resp = client.get("/api/ddd/brains")
        assert resp.status_code == 200
        n_projects = len(resp.json()["brains"])
        assert n_projects >= 2, "test needs ≥2 projects to distinguish once-vs-per-project"
        # The whole point: ONE aggregate scan, not one per project.
        assert calls["n"] == 1, (
            f"collect() called {calls['n']}× for {n_projects} projects — "
            f"expected exactly 1 (aggregate-once-then-partition)"
        )
        # the desktop's own read of the queue is recent: the gallery uses it, no second scan
        import routers.ddd_brain as m
        again = lambda: (m._GALLERY.update(of=None), client.get("/api/ddd/brains"))[1]  # noqa: E731
        assert again().status_code == 200 and calls["n"] == 1
        # a read that began before the last one and ends after it changes nothing
        root, at, _ = aa._LAST_COUNTS
        monkeypatch.setattr(aa, "_LAST_COUNTS", (root, at + 5, {"newer": {"job": 1}}))
        real_collect(aa.Path(root))
        assert aa._LAST_COUNTS[2] == {"newer": {"job": 1}}
        # an old one is read again
        root, at, counts = aa._LAST_COUNTS
        monkeypatch.setattr(aa, "_LAST_COUNTS", (root, at - aa.COUNTS_FRESH_S - 10, counts))
        assert again().status_code == 200 and calls["n"] == 2

    def test_no_recall_heat_number_anywhere(self, client):
        """ref_count is dead → NO heat/crown/recall number in the payload (R30#4)."""
        raw = client.get("/api/ddd/brains").text.lower()
        for banned in ("ref_count", "refcount", "recall_heat", "recallheat", "crown"):
            assert banned not in raw


@pytest.mark.usefixtures("hermetic_workspace")
class TestBrainDetail:
    """GET /api/ddd/brains/{name} — Brain view data (AC2)."""

    def test_returns_six_sections(self, client):
        resp = client.get("/api/ddd/brains/SwarmAI")
        assert resp.status_code == 200
        detail = resp.json()
        keys = [s["key"] for s in detail["sections"]]
        assert keys == [
            "identity", "knowledge", "gates",
            "capabilities", "delivery", "refresher",
        ]
        # each section carries a stable circled-number label + curator + own/govern.
        by_key = {s["key"]: s for s in detail["sections"]}
        assert by_key["identity"]["num"] == "①"
        assert by_key["refresher"]["num"] == "⑥"
        assert by_key["knowledge"]["ownGovern"] == "OWN"
        assert by_key["delivery"]["ownGovern"] == "GOVERN"

    def test_knowledge_members_carry_mtime_and_entrycount(self, client):
        """run_a607f2b0: the 4 DDD-doc hero cards need per-doc last-updated + entry
        count. The knowledge-section members MUST carry mtime (human relative, from
        filesystem stat — works for gitignored projects) + entryCount (per-file).
        Non-knowledge members (identity/delivery/…) do NOT get these fields."""
        detail = client.get("/api/ddd/brains/SwarmAI").json()
        by_key = {s["key"]: s for s in detail["sections"]}
        kmembers = by_key["knowledge"]["members"]
        assert kmembers, "SwarmAI must have canonical ② docs"
        for m in kmembers:
            assert "mtime" in m and isinstance(m["mtime"], str) and m["mtime"], \
                f"knowledge member {m['path']} missing human mtime"
            assert "entryCount" in m and isinstance(m["entryCount"], int), \
                f"knowledge member {m['path']} missing per-file entryCount"
        # per-file entryCount must equal a direct parse of THAT file (not the project total)
        from core.ddd_entry_lifecycle import parse_entries
        from core.ddd_paths import ddd_path
        tech = next((m for m in kmembers if m["path"].endswith("TECH.md")), None)
        if tech:
            p = ddd_path(_swarmai_dir(), "TECH.md")
            assert tech["entryCount"] == len(parse_entries(p.read_text()))

    def test_gallery_members_have_no_mtime(self, client):
        """The mtime/entryCount enrichment is DETAIL-only — the cheap gallery
        projection must not carry it (it has no sections/members at all)."""
        b = {x["name"]: x for x in client.get("/api/ddd/brains").json()["brains"]}["SwarmAI"]
        assert "sections" not in b  # gallery is the cheap projection, no member enrichment

    def test_delivery_and_refresher_are_single_files_not_root_dump(self, client):
        """Gate-1 revision: ⑤/⑥ resolve to '.' (root) — must be enumerated as the
        single well-known file, NEVER by iterdir-ing the whole project root."""
        detail = client.get("/api/ddd/brains/SwarmAI").json()
        by_key = {s["key"]: s for s in detail["sections"]}

        deliv_members = [m["path"] for m in by_key["delivery"]["members"]]
        refr_members = [m["path"] for m in by_key["refresher"]["members"]]

        # ⑤ = bindings.yaml only (if present); NOT AGENTS.md / aim.json / assets/…
        assert all(m.endswith("bindings.yaml") for m in deliv_members)
        # ⑥ = REFRESHER.md only.
        assert all(m.endswith("REFRESHER.md") for m in refr_members)
        # A root-dump bug would list dozens of members; single-file sections have ≤1.
        assert len(deliv_members) <= 1
        assert len(refr_members) <= 1

    def test_knowledge_entries_match_parse_entries(self, client):
        """AC2: ② per-entry type histogram equals a direct parse_entries call."""
        from collections import Counter
        from core.ddd_entry_lifecycle import parse_entries
        from core.ddd_paths import ddd_path

        tech = ddd_path(_swarmai_dir(), "TECH.md")
        direct = parse_entries(tech.read_text())
        direct_hist = Counter(e.entry_type for e in direct)

        detail = client.get("/api/ddd/brains/SwarmAI").json()
        knowledge = next(s for s in detail["sections"] if s["key"] == "knowledge")
        # entries carry the real per-entry fields.
        tech_entries = [e for e in knowledge["entries"]
                        if e.get("file", "").endswith("TECH.md")]
        assert tech_entries, "expected TECH.md entries in the knowledge section"
        for e in tech_entries[:5]:
            assert e["entryType"] in {
                "guideline", "pitfall", "decision", "model",
                "process", "principle", "correction",
            }
        assert all(set(e) == {"title", "entryType", "section", "source", "file"}
                   for e in tech_entries)

        api_hist = Counter(e["entryType"] for e in tech_entries)
        assert api_hist == direct_hist

    def test_empty_gates_marked_complete_not_broken(self, client):
        """R31: an empty ③Gates section is COMPLETE, not degraded."""
        detail = client.get("/api/ddd/brains/SwarmAI").json()
        gates = next(s for s in detail["sections"] if s["key"] == "gates")
        if not gates["members"]:
            assert gates["completeNotBroken"] is True

    def test_unknown_brain_returns_404(self, client):
        resp = client.get("/api/ddd/brains/NoSuchProjectXYZ")
        assert resp.status_code == 404

    def test_has_code_intel_reflects_the_owned_graph(self, tmp_path, own_local_root):
        """hasCodeIntel is whether a graph of a repo the Brain owns exists on disk, not
        its ``kind``. A db left in the project directory (the old home) is not one."""
        from core.code_intel import invalidate_cache
        from core.code_intel.graph_store import GraphStore
        from core.code_intel.local_roots import db_path
        from routers.ddd_brain import _brain_detail
        proj = tmp_path / "Projects" / "Demo"
        proj.mkdir(parents=True)
        GraphStore(proj / "code_intel.db").close()
        repo = tmp_path / "repo"
        repo.mkdir()
        invalidate_cache("Demo")
        assert _brain_detail(proj)["hasCodeIntel"] is False
        own_local_root("Demo", repo)
        assert _brain_detail(proj)["hasCodeIntel"] is False     # owned, not built yet
        GraphStore(db_path(repo)).close()
        assert _brain_detail(proj)["hasCodeIntel"] is True


class TestResilience:
    """Gate-2 adversarial finding: a non-UTF-8 ② doc must NOT 500 the gallery."""

    def test_non_utf8_doc_does_not_crash_gallery(self, client, tmp_path, monkeypatch):
        """A canonical doc with invalid UTF-8 bytes → read_text raises
        UnicodeDecodeError (a ValueError, NOT OSError). The gallery must degrade
        (that project's type counts = 0), never return 500. Mutation check:
        revert the `except (OSError, ValueError, UnicodeError)` to `except OSError`
        and this test goes RED (the request 500s)."""
        import routers.ddd_brain as mod

        # Build a fake Projects/ with one project carrying a non-UTF-8 TECH.md.
        projects = tmp_path / "Projects"
        proj = projects / "BadUtf8"
        (proj / "2-understanding").mkdir(parents=True)
        (proj / ".project.json").write_text('{"name":"BadUtf8"}')
        # 0xFF is invalid UTF-8 → read_text(encoding="utf-8") raises UnicodeDecodeError.
        (proj / "2-understanding" / "TECH.md").write_bytes(b"# T\n- **x** stuff \xff\xfe bad")

        monkeypatch.setattr(mod, "_projects_root", lambda: projects)
        monkeypatch.setattr(mod, "_workspace_root", lambda: tmp_path)

        resp = client.get("/api/ddd/brains")
        assert resp.status_code == 200  # NOT 500
        brains = {b["name"]: b for b in resp.json()["brains"]}
        assert "BadUtf8" in brains
        # the unreadable doc degrades to 0 entries, doesn't crash.
        assert all(v == 0 for v in brains["BadUtf8"]["typeCounts"].values())


class TestPathTraversal:
    """Security: {name} → filesystem path is the only external→FS surface, and one
    endpoint reads the files of the Brain it names. Force the escape (R28/GUI15:
    a security guard needs a test that FORCES the traversal, not just the happy 404).

    Mutation check: delete the `if pd.parent != root: return None` containment line
    in _resolve_brain_dir (ddd_brain.py) and the tmp-dir escape assertion below goes
    RED (the crafted name would resolve to a dir outside Projects/)."""

    def test_resolve_rejects_traversal_names(self, tmp_path, monkeypatch):
        """_resolve_brain_dir must return None for any name that escapes Projects/,
        even when the escape target genuinely exists on disk."""
        import routers.ddd_brain as mod

        projects = tmp_path / "Projects"
        (projects / "RealBrain").mkdir(parents=True)
        (projects / "RealBrain" / ".project.json").write_text('{"name":"RealBrain"}')
        # A real, resolvable dir OUTSIDE Projects/ that a traversal would reach:
        secret = tmp_path / "secret"
        secret.mkdir()
        (secret / ".project.json").write_text('{"name":"secret"}')  # even if it looks like a project

        monkeypatch.setattr(mod, "_projects_root", lambda: projects)
        monkeypatch.setattr(mod, "_workspace_root", lambda: tmp_path)

        # Sanity: the legit direct child resolves.
        assert mod._resolve_brain_dir("RealBrain") is not None
        # Every escape shape → None (containment: pd.parent must be Projects/).
        for evil in (
            "../secret",            # relative parent escape to a real project-looking dir
            "../../etc",            # deep escape
            "RealBrain/../../secret",
            "/etc",                 # absolute path
            "..",                   # the Projects parent itself
            "sub/child",            # a non-direct child (nested) is not a brain
        ):
            assert mod._resolve_brain_dir(evil) is None, f"traversal not blocked: {evil!r}"

    def test_http_traversal_name_404s(self, client):
        """The HTTP surface never serves a path outside Projects/. Starlette
        normalizes `%2e%2e` at routing; the containment check backstops the rest."""
        for evil in ("..", "%2e%2e", "..%2f..%2fetc", "RealBrain%2f..%2f..%2fsecret"):
            resp = client.get(f"/api/ddd/brains/{evil}")
            assert resp.status_code == 404, f"{evil!r} did not 404 (status {resp.status_code})"


def _swarmai_dir() -> Path:
    """Resolve the SwarmAI project dir from the active (fixture) workspace."""
    from routers.ddd_brain import _projects_root

    return _projects_root() / "SwarmAI"


class TestBrainDetailSections:

    def test_no_spec_details_field(self, tmp_path):
        """spec-details left the product (design 2026-10-27 §5.9): no specs field."""
        from routers import ddd_brain as m
        pd = tmp_path / "Proj"
        (pd / "spec-details").mkdir(parents=True)
        (pd / "spec-details" / "x.spec.md").write_text("# spec")
        assert "specs" not in m._brain_detail(pd)

    def test_sections_still_six_untouched(self, tmp_path):
        """AC4: _brain_detail keeps the six sections (six-section invariant)."""
        from routers import ddd_brain as m
        assert len(m._SECTIONS) == 6
        pd = tmp_path / "P"
        pd.mkdir()
        detail = m._brain_detail(pd)
        assert len(detail["sections"]) == 6


class TestHealthBlockInBrainDetail:
    """DDD Health Metrics (run 1, backend read side): _brain_detail returns a
    `health` block with admission-passing metrics, every value recomputed on
    read. The GET path never calls compute_section_health (the writer) and carries
    no trust score."""

    def test_health_block_present_with_keys(self, tmp_path):
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        pd.mkdir()
        detail = m._brain_detail(pd)
        assert "health" in detail
        h = detail["health"]
        for k in ("escalationPending", "recall", "recentActivity"):
            assert k in h, f"missing health key {k}: {h}"
        # The section trust score had no producer (nothing writes section_health.json
        # any more), so the payload no longer carries it.
        for k in ("noise", "trust", "diagnostics", "computedAt"):
            assert k not in h, f"retired health key {k} is back: {h}"

    def test_no_cultivation_health_block(self, tmp_path):
        """The legacy proposal path's outcomes sink is gone; health carries no
        `cultivation` block."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        pd.mkdir()
        assert "cultivation" not in m._brain_detail(pd)["health"]

    def test_recall_is_experimental_null(self, tmp_path):
        """recall carries no fabricated value — {value:None, experimental:True}
        (no cheap per-DDD recall metric exists; recall_suite is pinned-corpus)."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        pd.mkdir()
        h = m._brain_detail(pd)["health"]
        assert h["recall"] == {"value": None, "experimental": True}

    def test_no_write_and_a_leftover_score_file_is_not_shown(self, tmp_path):
        """A GET never writes section_health.json, and an old one left on disk (no job
        writes it any more) does not come back as a trust figure."""
        import json as _json
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        pd.mkdir()
        health_file = pd / ".artifacts" / "section_health.json"
        assert not health_file.exists()
        m._brain_detail(pd)
        assert not health_file.exists(), "GET path wrote section_health.json — forbidden"
        health_file.parent.mkdir()
        health_file.write_text(_json.dumps({"computed_at": "2026-10-26T00:00:00Z",
                                            "docs": {"TECH.md": {"sections": {"A": {"trust": "high"}}}}}))
        h = m._brain_detail(pd)["health"]
        assert not {"trust", "diagnostics", "computedAt"} & set(h), h

    def test_summary_health_unchanged(self, tmp_path):
        """_brain_summary (gallery) is NOT enriched — its health keeps exactly the
        3 gallery keys (no per-open compute N-globs the gallery)."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        pd.mkdir()
        summ = m._brain_summary(pd)
        assert set(summ["health"].keys()) == {
            "pending", "liveRun", "lastChangeRelative"
        }


class TestUnifiedBrainStateBuilder:
    """Cycle-1 unify: a SINGLE build_brain_state(project_dir, *, with_noise) is the
    sole state/health constructor. _brain_summary and _brain_detail both delegate to
    it — no second, independent health builder (the fork this run kills).
    """

    def test_single_builder_exists_and_both_routes_delegate(self):
        from routers import ddd_brain as m
        import inspect
        assert hasattr(m, "build_brain_state"), "the single builder must exist"
        # both callers delegate to it (source-level, R27 no-fork proof)
        assert "build_brain_state" in inspect.getsource(m._brain_summary)
        assert "build_brain_state" in inspect.getsource(m._brain_detail)

    def test_detail_path_is_superset_of_gallery(self, monkeypatch, tmp_path):
        """with_noise=True adds the detail metrics (escalation/recall/activity)
        ON TOP of the cheap base — one shape, superset."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        state = m.build_brain_state(pd, with_noise=True)
        h = state["health"]
        assert set(h.keys()) == {
            # cheap base (superset, not a different shape)
            "pending", "liveRun", "lastChangeRelative",
            # detail metrics
            "escalationPending", "recall", "recentActivity",
        }

    def test_detail_includes_recent_activity(self, monkeypatch, tmp_path):
        """Detail exposes recentActivity = CDF writes into this DDD in the last 30 days,
        counted in the write journal (value, not size)."""
        from datetime import datetime, timezone
        from routers import ddd_brain as m
        now = datetime.now(timezone.utc).isoformat()
        _journal([("P", now)] * 3)
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        h = m.build_brain_state(pd, with_noise=True)["health"]
        assert h["recentActivity"] == 3

    def test_recent_activity_without_a_journal_is_zero(self, monkeypatch, tmp_path):
        """No CDF journal yet (fresh install) → recentActivity is 0, never None; and an old
        ddd-changelog.jsonl left on disk is not read any more."""
        import json as _json
        from datetime import datetime, timezone
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        (pd / ".artifacts" / "ddd-changelog.jsonl").write_text(
            _json.dumps({"timestamp": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
        h = m.build_brain_state(pd, with_noise=True)["health"]
        assert h["recentActivity"] == 0

    def test_gallery_omits_recent_activity(self, monkeypatch, tmp_path):
        """recentActivity is not a health key on the gallery (with_noise=False): the
        cheap 3-key health base stays exact (Principle-1 / perf: gallery is minimal)."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        h = m.build_brain_state(pd, with_noise=False)["health"]
        assert "recentActivity" not in h

    def test_recent_activity_is_a_sibling_on_both_densities(self, monkeypatch, tmp_path):
        """The Hub's LEARNED total reads recentActivity from the gallery: a top-level
        sibling of health (like typeCounts), the same number detail health carries."""
        from datetime import datetime, timedelta, timezone
        from routers import ddd_brain as m
        now = datetime.now(timezone.utc)
        _journal([("P", now.isoformat()), ("P", now.isoformat()),
                  ("P", (now - timedelta(days=40)).isoformat())])
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        gallery = m.build_brain_state(pd, with_noise=False)
        detail = m.build_brain_state(pd, with_noise=True)
        assert gallery["recentActivity"] == 2
        assert detail["recentActivity"] == 2 == detail["health"]["recentActivity"]

    def test_placeholder_description_reads_as_none(self, tmp_path):
        """The create-time aim.json description describes the format, not the Brain:
        the card shows 'no description yet' instead of repeating it on every card."""
        from routers import ddd_brain as m
        from core.swarm_workspace_manager import DEFAULT_AIM_DESCRIPTION
        import json as _json

        pd = tmp_path / "Payments"
        pd.mkdir()
        aim = pd / "aim.json"
        aim.write_text(_json.dumps({"description": DEFAULT_AIM_DESCRIPTION.replace("{project_name}", "Payments")}))
        assert m._read_description(pd) is None
        aim.write_text(_json.dumps({"description": "Card payments and refunds"}))
        assert m._read_description(pd) == "Card payments and refunds"
        # another Brain's placeholder text is not this Brain's placeholder: kept as written
        aim.write_text(_json.dumps({"description": DEFAULT_AIM_DESCRIPTION.replace("{project_name}", "Other")}))
        assert m._read_description(pd) is not None

    def _mk_typed_doc(self, pd):
        """A ② canonical doc with typed entries spanning all 3 layers. Canonical
        docs resolve under 2-understanding/ (ddd_path), so write there."""
        from core.ddd_paths import ddd_path
        (pd / ".artifacts").mkdir(parents=True, exist_ok=True)
        tech = ddd_path(pd, "TECH.md")
        tech.parent.mkdir(parents=True, exist_ok=True)
        tech.write_text(
            "# T\n\n## Principles\n"
            "- [principle] **P one** — text\n  <!-- ref:0 | last:none | decay:active -->\n"
            "- [correction] **C one** — text\n  <!-- ref:0 | last:none | decay:active -->\n"
            "## Decisions\n"
            "- [decision] **D one** — text\n  <!-- ref:0 | last:none | decay:active -->\n"
            "- [model] **M one** — text\n  <!-- ref:0 | last:none | decay:active -->\n"
            "## Guidelines\n"
            "- [guideline] **G one** — text\n  <!-- ref:0 | last:none | decay:active -->\n"
            "- [pitfall] **PIT one** — text\n  <!-- ref:0 | last:none | decay:active -->\n",
            encoding="utf-8",
        )

    def test_typecounts_is_sibling_of_health_both_densities(self, monkeypatch, tmp_path):
        """typeCounts (7-type histogram for the ontology bar) is a SIBLING of health
        (like lifecycleStage), NOT nested inside health — so the gallery's exact
        3-key health shape is preserved. Present on BOTH densities."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        self._mk_typed_doc(pd)
        for wn in (False, True):
            st = m.build_brain_state(pd, with_noise=wn)
            assert "typeCounts" in st, f"typeCounts must be a top-level sibling (with_noise={wn})"
            assert "typeCounts" not in st["health"], "must NOT be nested in health (breaks exact-key test)"
            tc = st["typeCounts"]
            # all 7 keys present, real counts from the doc above
            assert set(tc.keys()) == {"guideline", "pitfall", "decision", "model", "process", "principle", "correction"}
            assert tc["principle"] == 1 and tc["correction"] == 1
            assert tc["decision"] == 1 and tc["model"] == 1
            assert tc["guideline"] == 1 and tc["pitfall"] == 1
            assert tc["process"] == 0

    def test_gallery_health_still_exactly_three_keys(self, monkeypatch, tmp_path):
        """Regression guard for the sibling decision: adding typeCounts must NOT
        leak into health — the gallery health stays exactly the 3 cheap keys."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        self._mk_typed_doc(pd)
        h = m.build_brain_state(pd, with_noise=False)["health"]
        assert set(h.keys()) == {"pending", "liveRun", "lastChangeRelative"}

    def test_recent_activity_counts_only_this_projects_finished_writes(self, monkeypatch, tmp_path):
        """Only finished CDF unit writes of THIS project in the last 30 days count: not an
        older write, not an unfinished one, not a user edit, not another project, and not a
        project whose name differs only in case."""
        from datetime import datetime, timedelta, timezone
        from routers import ddd_brain as m
        now = datetime.now(timezone.utc)
        _journal([
            ("P", now.isoformat()),                                   # in
            ("P", now.isoformat()),                                   # in
            ("P", (now - timedelta(days=60)).isoformat()),            # old → out
            ("P", now.isoformat(), "ingestion_unit", "planned"),      # unfinished → out
            ("P", now.isoformat(), "user_edit"),                      # not a CDF unit → out
            ("Q", now.isoformat()),                                   # another project → out
            ("p", now.isoformat()),                                   # case differs → out
        ])
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        h = m.build_brain_state(pd, with_noise=True)["health"]
        assert h["recentActivity"] == 2

    def test_shared_parse_grouped_keyed_by_section_member_rel(self, tmp_path):
        """_parse_knowledge_docs_grouped keys by the SAME rel string _section_members
        yields, so entryCount lookup (len(parsed[m['path']])) can never miss."""
        from routers import ddd_brain as m
        from core.ddd_paths import ddd_path
        from core.project_registry import DDD_CANONICAL_DOCS
        pd = tmp_path / "P"; pd.mkdir()
        doc = DDD_CANONICAL_DOCS[0]
        p = ddd_path(pd, doc)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            "## Guidelines\n"
            "- [guideline] **A note** — x (2026-01-01)\n"
            "  <!-- ref:1 | last:2026-01-01 | decay:active -->\n",
            encoding="utf-8",
        )
        grouped = m._parse_knowledge_docs_grouped(pd)
        member_rels = set(m._section_members(pd, "knowledge"))
        # every grouped key IS a knowledge member rel (keys align → entryCount hits)
        assert set(grouped.keys()) <= member_rels
        rel = m._rel(pd, p)
        assert rel in grouped and len(grouped[rel]) == 1

    def test_detail_entrycount_equals_direct_parse(self, tmp_path):
        """entryCount (now len(parsed[path])) must equal a direct parse of that file —
        the byte-identity guarantee for the merged parse."""
        from routers import ddd_brain as m
        from core.ddd_paths import ddd_path
        from core.project_registry import DDD_CANONICAL_DOCS
        pd = tmp_path / "P"; pd.mkdir()
        doc = DDD_CANONICAL_DOCS[0]
        p = ddd_path(pd, doc)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            "## Guidelines\n"
            "- [guideline] **One** — a (2026-01-01)\n"
            "  <!-- ref:1 | last:2026-01-01 | decay:active -->\n"
            "- [pitfall] **Two** — b (2026-01-01)\n"
            "  <!-- ref:1 | last:2026-01-01 | decay:active -->\n",
            encoding="utf-8",
        )
        from core.ddd_entry_lifecycle import parse_entries
        detail = m._brain_detail(pd)
        know = next(s for s in detail["sections"] if s["key"] == "knowledge")
        mem = next(x for x in know["members"] if x["path"] == m._rel(pd, p))
        assert mem["entryCount"] == len(parse_entries(p.read_text(encoding="utf-8"))) == 2

    def test_gallery_stats_shared_vs_selfparse_identical(self, tmp_path):
        """_gallery_entry_stats(parsed=...) is byte-identical to the self-parse path."""
        from routers import ddd_brain as m
        from core.ddd_paths import ddd_path
        from core.project_registry import DDD_CANONICAL_DOCS
        pd = tmp_path / "P"; pd.mkdir()
        doc = DDD_CANONICAL_DOCS[0]
        p = ddd_path(pd, doc)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            "## Guidelines\n"
            "- [guideline] **Active** — a (2026-01-01)\n"
            "  <!-- ref:1 | last:2026-01-01 | decay:active -->\n"
            "- [pitfall] **Dormant** — b (2026-01-01)\n"
            "  <!-- ref:0 | last:2026-01-01 | decay:dormant -->\n",
            encoding="utf-8",
        )
        self_parsed = m._gallery_entry_stats(pd)
        shared = m._gallery_entry_stats(pd, parsed=m._parse_knowledge_docs_grouped(pd))
        assert self_parsed == shared
        assert self_parsed == {"typeCounts": {
            "guideline": 1, "pitfall": 1, "decision": 0, "model": 0,
            "process": 0, "principle": 0, "correction": 0,
        }}

    def test_batch_git_status_rename_keys_new_path(self, tmp_path, monkeypatch):
        """_batch_git_status parses a porcelain -z rename (R<sp>new\\0old\\0) → keys the
        NEW path as 'renamed', consuming BOTH fields (does not misread old as a code)."""
        from routers import ddd_brain as m
        import subprocess as _sp
        pd = tmp_path / "Projects" / "P"
        pd.mkdir(parents=True)
        (tmp_path / ".git").mkdir()  # make _workspace_root()/.git exist
        monkeypatch.setattr(m, "_workspace_root", lambda: tmp_path)

        class _R:
            returncode = 0
            # two entries: a rename (new\0old) then a normal modified file
            stdout = "R  Projects/P/new.md\0Projects/P/old.md\0 M Projects/P/other.md\0"
        monkeypatch.setattr(_sp, "run", lambda *a, **k: _R())
        out = m._batch_git_status(pd)
        assert out.get("Projects/P/new.md") == "renamed"
        assert out.get("Projects/P/other.md") == "modified"
        # the OLD path must NOT leak in as a bogus status (it was consumed by the rename)
        assert "Projects/P/old.md" not in out

    def test_batch_git_status_absent_git_returns_empty(self, tmp_path, monkeypatch):
        """No .git → {} so every member lookup falls back to 'clean' (parity with the
        per-file _file_git_status .git-absent path)."""
        from routers import ddd_brain as m
        pd = tmp_path / "Projects" / "P"
        pd.mkdir(parents=True)
        monkeypatch.setattr(m, "_workspace_root", lambda: tmp_path)  # no .git created
        assert m._batch_git_status(pd) == {}

    def test_map_git_xy_all_codes(self):
        """The shared XY→status mapping covers every code _file_git_status used to map
        inline (SSOT — batch + per-file agree)."""
        from routers.ddd_brain import _map_git_xy
        assert _map_git_xy("UU") == "conflicting"
        assert _map_git_xy("R ") == "renamed"
        assert _map_git_xy("??") == "untracked"
        assert _map_git_xy("D ") == "deleted"
        assert _map_git_xy("A ") == "added"
        assert _map_git_xy("M ") == "modified"
        assert _map_git_xy(" M") == "modified"


class TestPerfDedupRun9af622ee:
    """run_9af622ee: kill two per-request perf debts in the brain DETAIL path +
    make _pending_count degrade-observable (GC19).

    - Detail path computed _pending_count TWICE (build_brain_state + _brain_detail_metrics).
      Now threaded through as one value → ONE scan per open.
    - _lifecycle_stage re-parsed the ② docs via _entry_count even though the detail
      path already parsed them. Now reuses the parsed count.
    - _pending_count's except now LOGS the failure type before returning 0 (was silent
      → a lying attention badge).
    All three keep the response JSON byte-identical (asserted).
    """

    def _mk_doc_with_entries(self, pd, n):
        """A ② canonical doc with n active knowledge entries under 2-understanding/."""
        from core.ddd_paths import ddd_path
        (pd / ".artifacts").mkdir(parents=True, exist_ok=True)
        tech = ddd_path(pd, "TECH.md")
        tech.parent.mkdir(parents=True, exist_ok=True)
        body = "# T\n\n## Guidelines\n" + "".join(
            f"- [guideline] **G{i}** — text\n  <!-- ref:0 | last:none | decay:active -->\n"
            for i in range(n)
        )
        tech.write_text(body, encoding="utf-8")

    def test_detail_calls_pending_count_once(self, monkeypatch, tmp_path):
        """AC5: the detail path (build_brain_state with_noise=True) must invoke
        _pending_count EXACTLY ONCE, not twice. The value is threaded into
        _brain_detail_metrics instead of a second collect() scan."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        calls = {"n": 0}

        def _counting(name):
            calls["n"] += 1
            return {"escalation": 2, "paused_run": 1}

        monkeypatch.setattr(m, "_pending_by_source", _counting)
        state = m.build_brain_state(pd, with_noise=True)
        assert calls["n"] == 1, f"_pending_count called {calls['n']}× on detail open — must be 1 (double-scan)"
        # value still correct in BOTH consumers (health.pending + escalationPending)
        assert state["health"]["pending"] == 3
        assert state["health"]["escalationPending"] == 3
        assert state["pendingBySource"] == {"escalation": 2, "paused_run": 1}

    def test_pending_split_by_source_sums_to_pending(self, monkeypatch, tmp_path):
        """The Hub names what waits (a Run, an escalation): the gallery's
        once-per-request aggregate arrives split by source and health.pending is its sum."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        (pd / ".artifacts").mkdir(parents=True)
        st = m._brain_summary(pd, {"paused_run": 2, "escalation": 1})
        assert st["pendingBySource"] == {"paused_run": 2, "escalation": 1}
        assert st["health"]["pending"] == 3
        assert m._brain_summary(pd, {})["health"]["pending"] == 0

    def test_detail_lifecycle_reuses_parsed_count(self, monkeypatch, tmp_path):
        """AC6: on the detail path (_brain_detail passes `parsed`), _lifecycle_stage
        must NOT call _entry_count — it reuses the already-parsed entry count."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        self._mk_doc_with_entries(pd, 4)
        called = {"entry_count": 0}
        real_ec = m._entry_count

        def _spy(pdir):
            called["entry_count"] += 1
            return real_ec(pdir)

        monkeypatch.setattr(m, "_entry_count", _spy)
        # detail path builds with parsed (via _parse_knowledge_docs_grouped)
        parsed = m._parse_knowledge_docs_grouped(pd)
        state = m.build_brain_state(pd, with_noise=True, parsed=parsed)
        assert called["entry_count"] == 0, (
            "_entry_count was called on the detail path — _lifecycle_stage should reuse "
            "the parsed count, not re-parse"
        )
        # and the stage is still correct (4 entries, no pending, no distribute → GROW)
        assert state["lifecycleStage"] == "GROW"

    def test_lifecycle_parsed_count_equals_entry_count(self, tmp_path):
        """The perf claim's correctness core: sum-over-parsed == _entry_count(project_dir).
        If these ever diverge, the reused count would report a wrong lifecycle stage."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        self._mk_doc_with_entries(pd, 7)
        parsed = m._parse_knowledge_docs_grouped(pd)
        assert sum(len(v) for v in parsed.values()) == m._entry_count(pd)

    def test_gallery_still_self_parses_lifecycle(self, monkeypatch, tmp_path):
        """The None-fallback: the gallery path (no parsed) still calls _entry_count —
        unchanged behavior, and the 4 existing _lifecycle_stage unit tests rely on it."""
        from routers import ddd_brain as m
        pd = tmp_path / "P"
        self._mk_doc_with_entries(pd, 2)
        called = {"n": 0}
        real_ec = m._entry_count
        monkeypatch.setattr(m, "_entry_count", lambda pdir: (called.__setitem__("n", called["n"] + 1) or real_ec(pdir)))
        m.build_brain_state(pd, with_noise=False)  # gallery → parsed is None
        assert called["n"] >= 1, "gallery path must still self-parse via _entry_count (None fallback)"

    def test_pending_count_logs_on_failure(self, monkeypatch, tmp_path, caplog):
        """AC4: _pending_count degrades OBSERVABLE — on an authority failure it LOGS
        the exception (was silent → lying '0 needs you' badge) AND still returns 0
        (list_brains needs no-500)."""
        import logging
        from routers import ddd_brain as m
        import core.attention_authority as aa

        def _boom(*a, **k):
            raise RuntimeError("authority down")

        monkeypatch.setattr(aa, "collect", _boom)
        monkeypatch.setattr(m, "_workspace_root", lambda: tmp_path)
        with caplog.at_level(logging.WARNING, logger="routers.ddd_brain"):
            result = m._pending_count("SomeBrain")
        assert result == 0, "must still return 0 (no-500 contract)"
        assert any("pending_count failed" in r.message for r in caplog.records), (
            "the failure must be LOGGED (degrade-observable), not silently swallowed"
        )

    def test_pending_count_is_not_a_silent_swallow(self):
        """Cross-check with the silent-swallow scanner: _pending_count's except must
        no longer be classified silent (it now logs)."""
        import inspect
        import sys
        sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
        import test_silent_except_baseline as scan
        from routers import ddd_brain as m
        src = inspect.getsource(m._pending_count)
        assert scan._find_silent_swallows(src, "<pending_count>") == [], (
            "_pending_count's except is still a silent swallow — it must log before return 0"
        )


class TestBrainDescription:
    """Item 2: BrainSummary carries a one-line `description` read from aim.json."""

    def test_read_description_from_aim(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        pd.mkdir()
        (pd / "aim.json").write_text('{"description": "A test brain for X."}', encoding="utf-8")
        assert m._read_description(pd) == "A test brain for X."

    def test_read_description_absent_aim_is_none(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "NoAim"
        pd.mkdir()
        assert m._read_description(pd) is None

    def test_read_description_no_field_is_none(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        pd.mkdir()
        (pd / "aim.json").write_text('{"kind": "knowledge"}', encoding="utf-8")
        assert m._read_description(pd) is None

    def test_read_description_malformed_aim_is_none(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        pd.mkdir()
        (pd / "aim.json").write_text('{not valid json', encoding="utf-8")
        assert m._read_description(pd) is None

    def test_read_description_non_string_field_is_none(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        pd.mkdir()
        (pd / "aim.json").write_text('{"description": {"nested": "obj"}}', encoding="utf-8")
        assert m._read_description(pd) is None

    def test_build_brain_state_includes_description_key(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        pd.mkdir()
        (pd / "aim.json").write_text('{"description": "Desc here."}', encoding="utf-8")
        state = m.build_brain_state(pd, with_noise=False)
        assert state.get("description") == "Desc here."

    def test_build_brain_state_description_none_when_absent(self, tmp_path):
        import routers.ddd_brain as m
        pd = tmp_path / "Proj"
        pd.mkdir()
        state = m.build_brain_state(pd, with_noise=False)
        assert "description" in state and state["description"] is None


class TestListBrainsLegDegradation:
    """Item 1 (Gate-2 hardening): list_brains gathers its 3 producer legs with
    return_exceptions=True — an UNFORESEEN raise in ONE leg must degrade THAT leg to
    its neutral fail-soft value and LOG, never 500 the whole gallery. Forces the
    normalization branch (R28: recovery path needs an execution test; gives the new
    return_exceptions code teeth — mutation-proven: drop the arg → this goes RED)."""

    def _one_brain_ws(self, tmp_path):
        import subprocess
        ws = tmp_path
        pd = ws / "Projects" / "Alpha"
        pd.mkdir(parents=True)
        (pd / "PRODUCT.md").write_text("# Alpha\n", encoding="utf-8")
        (pd / ".project.json").write_text('{"name": "Alpha"}', encoding="utf-8")  # gallery-visible
        subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=ws, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=ws, check=True)
        subprocess.run(["git", "add", "-A"], cwd=ws, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=ws, check=True)
        return ws

    def test_runs_leg_raise_degrades_not_500(self, tmp_path, monkeypatch, caplog):
        import asyncio
        import logging
        import routers.ddd_brain as m
        ws = self._one_brain_ws(tmp_path)
        monkeypatch.setattr(m, "_workspace_root", lambda: ws)

        # Force the runs leg to raise an UNFORESEEN error.
        def _boom(_ws):
            raise RuntimeError("run index exploded")
        monkeypatch.setattr(m, "_run_facts", _boom)

        with caplog.at_level(logging.WARNING, logger="routers.ddd_brain"):
            result = asyncio.run(m.list_brains())

        brains = result["brains"] if isinstance(result, dict) else result
        # no 500: the gallery still lists the brain
        assert any(b["name"] == "Alpha" for b in brains), "gallery must still render despite a leg raise"
        # the raised leg is logged (degrade-observable, not silent)
        assert any("runs" in r.message and "degraded" in r.message for r in caplog.records), (
            "a leg raise must be LOGGED as degraded, not silently swallowed"
        )


class TestGalleryAnswersFromItsLastResult:
    """GET /ddd/brains: the last answer at once, a new one behind it; another set of Brains is
    waited for."""

    @pytest.fixture
    def slow(self, monkeypatch, tmp_path):
        """The router with two Brains and readings that end when they are let go."""
        import asyncio
        import routers.ddd_brain as m
        names, state = ["Alpha", "Beta"], {"n": 0, "go": None}
        monkeypatch.setattr(m, "_list_project_dirs", lambda: [tmp_path / n for n in names])
        monkeypatch.setattr(m, "_workspace_root", lambda: tmp_path)
        monkeypatch.setattr(m, "get_pinned_projects", lambda: ["Alpha"])
        monkeypatch.setattr(m, "_GALLERY", {"of": None, "data": None, "at": 0.0, "task": None, "task_of": None})

        async def gallery(dirs, behind=False):
            state["n"] += 1
            n = state["n"]
            if state["go"] is not None:
                await state["go"].wait()
            return {"brains": [{"name": d.name, "read": n} for d in dirs], "general": None}
        monkeypatch.setattr(m, "_gallery", gallery)
        return m, names, state, asyncio

    def test_a_slow_reading_never_holds_the_answer(self, slow):
        m, _names, state, asyncio = slow

        async def go():
            first = await m.list_brains()
            assert [b["read"] for b in first["brains"]] == [1, 1] and first["pinned"] == ["Alpha"]
            assert first["refreshing"] is False
            m._GALLERY["at"] -= m.GALLERY_FRESH_S + 1
            state["go"] = asyncio.Event()                       # the next reading does not end
            for _ in range(3):
                held = await asyncio.wait_for(m.list_brains(), 1)
                assert [b["read"] for b in held["brains"]] == [1, 1] and held["refreshing"] is True
            assert state["n"] == 2                              # one reading for all of them
            state["go"].set()
            await m._GALLERY["task"]
            await asyncio.sleep(0)
            new = await m.list_brains()
            assert [b["read"] for b in new["brains"]] == [2, 2] and new["refreshing"] is False
        asyncio.run(go())

    def test_after_a_change_the_list_is_read_again_and_not_from_before_it(self, slow):
        """``fresh``: a young answer is read again behind, and a reading that began before the
        change neither counts as the new one nor takes its place when it ends later."""
        m, _names, state, asyncio = slow

        async def go():
            await m.list_brains()
            changed = await m.list_brains(fresh=True)
            assert changed["refreshing"] is True
            await m._GALLERY["task"]
            await asyncio.sleep(0)
            assert (await m.list_brains())["brains"][0]["read"] == 2
            m._GALLERY["at"] -= m.GALLERY_FRESH_S + 1
            state["go"] = asyncio.Event()
            await m.list_brains()                               # a reading that began before
            await asyncio.sleep(0)
            early, state["go"] = state["go"], asyncio.Event()
            old = m._GALLERY["task"]
            await m.list_brains(fresh=True)
            new = m._GALLERY["task"]
            await asyncio.sleep(0)
            state["go"].set()
            await new
            early.set()
            await old
            await asyncio.sleep(0)
            assert (await m.list_brains())["brains"][0]["read"] == 4
        asyncio.run(go())

    def test_a_reading_behind_leaves_a_worker_to_who_waits(self, slow, monkeypatch):
        """Ten slow Brains are read behind the last answer: the next asker lists its folders at
        once, beside them, on the same pool of two."""
        m, names, _state, asyncio = slow
        import threading, time
        from core import executors
        monkeypatch.undo()
        go_on, running, most = threading.Event(), [], []

        def summary(d, *_a):
            running.append(d.name)
            most.append(len(running))
            go_on.wait(5)
            running.remove(d.name)
            return {"name": d.name}
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(m, "_brain_summary", summary)
            mp.setattr(m, "_general_summary", lambda: None)
            mp.setattr(m, "_run_facts", lambda _ws: {})

            async def go():
                reading = asyncio.ensure_future(m._gallery([Path(f"/none/b{i}") for i in range(10)], True))
                while not running:
                    await asyncio.sleep(0.01)
                t = time.monotonic()
                await executors.run_nav(lambda: None)
                took = time.monotonic() - t
                go_on.set()
                await reading
                return took
            assert asyncio.run(go()) < 1 and max(most) == 1

    def test_a_new_brain_is_in_the_very_next_answer(self, slow):
        m, names, state, asyncio = slow

        async def go():
            await m.list_brains()
            names.append("Gamma")
            assert [b["name"] for b in (await m.list_brains())["brains"]] == ["Alpha", "Beta", "Gamma"]
        asyncio.run(go())

    def test_a_reading_that_failed_leaves_the_last_answer(self, slow, monkeypatch):
        m, _names, state, asyncio = slow

        async def broken(_dirs, behind=False):
            raise OSError("disk")

        async def go():
            await m.list_brains()
            m._GALLERY["at"] -= m.GALLERY_FRESH_S + 1
            monkeypatch.setattr(m, "_gallery", broken)
            for _ in range(2):
                assert [b["read"] for b in (await m.list_brains())["brains"]] == [1, 1]
                await asyncio.sleep(0.01)
        asyncio.run(go())


class TestGallerySlowLog:
    """GET /ddd/brains logs its per-leg timings when slow (design S4: measure first),
    and stays silent when fast."""

    def _stub(self, monkeypatch, tmp_path):
        import routers.ddd_brain as m
        monkeypatch.setattr(m, "_list_project_dirs", lambda: [])
        monkeypatch.setattr(m, "_run_facts", lambda ws: {})
        monkeypatch.setattr(m, "_workspace_root", lambda: tmp_path)
        monkeypatch.setattr(m, "get_pinned_projects", lambda: [])
        return m

    def test_slow_gallery_logs_each_leg(self, monkeypatch, tmp_path, caplog):
        import asyncio
        import logging
        m = self._stub(monkeypatch, tmp_path)
        monkeypatch.setattr(m, "_SLOW_GALLERY_MS", -1)      # everything counts as slow
        with caplog.at_level(logging.WARNING, logger=m.logger.name):
            asyncio.run(m.list_brains())
        msg = next(r.getMessage() for r in caplog.records if "brains gallery slow" in r.getMessage())
        for leg in ("pending", "runs", "summaries"):
            assert leg in msg

    def test_a_slow_learned_count_alone_is_logged(self, monkeypatch, tmp_path, caplog):
        """Does the total include the learned-this-week count? Measured outside it, a
        7-9 s gallery (that count) logged nothing."""
        import asyncio
        import logging
        import time
        import core.brain_knowledge as bk
        m = self._stub(monkeypatch, tmp_path)
        monkeypatch.setattr(m, "_SLOW_GALLERY_MS", 150)

        def slow_counts(ws, names, now=None):
            time.sleep(0.3)
            return {}

        monkeypatch.setattr(bk, "week_counts", slow_counts)
        with caplog.at_level(logging.WARNING, logger=m.logger.name):
            asyncio.run(m.list_brains())
        msg = next(r.getMessage() for r in caplog.records if "brains gallery slow" in r.getMessage())
        assert "learned" in msg

    def test_fast_gallery_logs_nothing(self, monkeypatch, tmp_path, caplog):
        import asyncio
        import logging
        m = self._stub(monkeypatch, tmp_path)
        with caplog.at_level(logging.WARNING, logger=m.logger.name):
            asyncio.run(m.list_brains())
        assert not [r for r in caplog.records if "brains gallery slow" in r.getMessage()]


def test_a_brains_pending_count_leaves_out_what_swarm_handles_itself(monkeypatch):
    """A Brain card counts only what waits on the person (attention ``handler``)."""
    import core.attention_authority as aa
    from routers import ddd_brain as m

    def _it(source, handler):
        return aa.AttentionItem(id=f"{source}:1", source=source, tier=aa.TIER_REVIEW,
                                brain="P", title="t", handler=handler)

    monkeypatch.setattr(aa, "collect", lambda *a, **k: aa.AttentionResult(
        items=[_it("escalation", "person"), _it("job_digest", "agent")]))
    assert m._pending_by_source("P") == {"escalation": 1}
