"""Feature Map files: strict schemas (R2.1) and where the folder lives (R2.2-R2.4)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from core.feature_map import files

FEATURES = """\
schema: 1
features:
  - id: home-a1b2
    title: Home opens
    target: web
    spec: specs/home.spec.ts
"""
TARGET = "id: web\nkind: web\n"


def _folder(tmp_path: Path, features: str = FEATURES, target: str = TARGET) -> Path:
    f = tmp_path / "f"
    (f / "targets").mkdir(parents=True)
    (f / "specs").mkdir()
    (f / "specs" / "home.spec.ts").write_text("// spec\n")
    (f / "features.yaml").write_text(features)
    (f / "targets" / "web.yaml").write_text(target)
    return f


def test_unknown_key_names_file_and_key(tmp_path):
    ok = files.load_folder(_folder(tmp_path / "ok"))
    assert [f.id for f in ok.features] == ["home-a1b2"] and "web" in ok.targets
    cases = [
        (FEATURES.replace("    target: web\n", "    target: web\n    colour: red\n"), TARGET,
         "features.yaml", "features[0].colour", "unknown key"),
        (FEATURES.replace("    title: Home opens\n", ""), TARGET,
         "features.yaml", "features[0].title", "required key missing"),
        (FEATURES.replace("schema: 1", "schema: 3"), TARGET, "features.yaml", "schema", "newer"),
        (FEATURES, TARGET + "prepare: ['npm ci']\n", "targets/web.yaml", "prepare[0]",
         "never a shell string"),
        (FEATURES, TARGET + "speed: fast\n", "targets/web.yaml", "speed", "unknown key"),
        (FEATURES.replace("specs/home.spec.ts", "specs/none.spec.ts"), TARGET,
         "features.yaml", "features[0].spec", "no such file"),
        (FEATURES.replace("target: web", "target: api"), TARGET,
         "features.yaml", "features[0].target", "no target api"),
    ]
    for i, (features, target, file, key, words) in enumerate(cases):
        with pytest.raises(files.FeatureMapError) as exc:
            files.load_folder(_folder(tmp_path / str(i), features, target))
        assert exc.value.file == file and exc.value.key == key, (i, str(exc.value))
        assert words in exc.value.problem, (i, exc.value.problem)


def test_a_service_says_whether_every_group_shares_it(tmp_path):
    svc = 'services: [{id: ui, argv: [x], ready: "http://127.0.0.1:1/"%s}]\n'
    for i, (extra, shared) in enumerate((("", False), (", shared: true", True), (", shared: false", False))):
        fmap = files.load_folder(_folder(tmp_path / str(i), target=TARGET + svc % extra))
        assert fmap.targets["web"].services[0].shared is shared
    with pytest.raises(files.FeatureMapError, match="true or false"):
        files.load_folder(_folder(tmp_path / "bad", target=TARGET + svc % ', shared: "yes"'))


def _brain(tmp_path: Path, worktree: Path) -> Path:
    p = tmp_path / "Projects" / "B"
    p.mkdir(parents=True)
    (p / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": "app", "kind": "external", "clone": "https://example.com/app.git",
        "worktree": str(worktree), "delivery_contract": {"remote_kind": "github-pr", "branch": "main",
        "review_path": "pr", "auto_send": "never"}}]}))
    return p


def test_location_recorded_once_and_followed(tmp_path, monkeypatch):
    checkout = tmp_path / "repo"
    checkout.mkdir()
    brain = _brain(tmp_path, checkout)
    # nothing recorded and no folder: no map
    assert files.location(brain, "app", checkout) == (None, "none")
    # a working checkout: repo, recorded on the binding
    monkeypatch.setattr(files, "rule", lambda _p, _r: "repo")
    folder, mode = files.choose_location(brain, "app", checkout)
    assert (folder, mode) == (checkout / ".swarmai" / "features", "repo")
    assert files.recorded(brain, "app") == "repo"
    assert [p.name for p in brain.glob("bindings.yaml.bak*")] == ["bindings.yaml.bak"], "the one before the write"
    from core.ddd_bindings import load_bindings
    assert load_bindings(brain / "bindings.yaml").bindings[0].features == "repo"
    # the recorded value is followed, not re-chosen (a mirror rule now says brain)
    monkeypatch.setattr(files, "rule", lambda _p, _r: "brain")
    assert files.choose_location(brain, "app", checkout)[1] == "repo"
    (folder / "targets").mkdir(parents=True)
    (folder / "features.yaml").write_text("schema: 1\nfeatures: []\n")
    assert files.location(brain, "app", checkout) == (folder, "repo")
    # a mirror (or the person asked): brain
    brain2 = _brain(tmp_path / "two", checkout)
    folder2, mode2 = files.choose_location(brain2, "app", checkout)
    assert mode2 == "brain" and folder2 == brain2 / ".artifacts" / "feature-map" / "app"
    brain3 = _brain(tmp_path / "three", checkout)
    monkeypatch.setattr(files, "rule", lambda _p, _r: "repo")
    assert files.choose_location(brain3, "app", checkout, keep_out_of_repo=True)[1] == "brain"
    # recorded brain wins over a repo folder that exists (after a relocate the value holds)
    (folder2 / "targets").mkdir(parents=True)
    (folder2 / "features.yaml").write_text("schema: 1\nfeatures: []\n")
    assert files.location(brain2, "app", checkout) == (folder2, "brain")


def test_rule_by_checkout_kind(tmp_path, monkeypatch):
    import core.repo_placement as rp
    monkeypatch.setattr(rp, "placement", lambda _p: {"app": {"checkout": "mirror"}})
    assert files.rule(tmp_path, "app") == "brain"
    monkeypatch.setattr(rp, "placement", lambda _p: {"app": {"checkout": "local"}})
    assert files.rule(tmp_path, "app") == "repo"
    monkeypatch.setattr(rp, "placement", lambda _p: {"app": {"checkout": "repos_dir:app"}})
    assert files.rule(tmp_path, "app") == "repo"


def test_content_hash_changes_with_the_spec(tmp_path):
    f = _folder(tmp_path)
    fmap = files.load_folder(f)
    h1 = files.content_hash(fmap, fmap.features[0])
    (f / "specs" / "home.spec.ts").write_text("// edited\n")
    assert files.content_hash(fmap, fmap.features[0]) != h1


def test_content_hash_follows_the_specs_local_imports(tmp_path):
    """A shared helper a spec imports changes the walk as much as the spec does; a spec
    without local imports keeps the hash it had before imports were counted."""
    f = _folder(tmp_path)
    fmap = files.load_folder(f)
    spec = f / "specs" / "home.spec.ts"
    spec.write_text("import { test } from '@playwright/test';\n")
    import hashlib, json
    plain = hashlib.sha256(json.dumps(fmap.features[0].raw, sort_keys=True, ensure_ascii=False).encode())
    plain.update(spec.read_bytes())
    assert files.content_hash(fmap, fmap.features[0]) == plain.hexdigest()[:16], "unchanged without imports"
    spec.write_text("import { test } from '@playwright/test';\nimport { open } from './helpers';\n")
    (f / "specs" / "helpers.ts").write_text("import { more } from './lib/more';\nexport const open = 1;\n")
    (f / "specs" / "lib").mkdir()
    (f / "specs" / "lib" / "more.ts").write_text("export const more = 1;\n")
    h1 = files.content_hash(fmap, fmap.features[0])
    (f / "specs" / "helpers.ts").write_text("import { more } from './lib/more';\nexport const open = 2;\n")
    h2 = files.content_hash(fmap, fmap.features[0])
    assert h2 != h1, "editing the helper starts the walk over"
    (f / "specs" / "lib" / "more.ts").write_text("export const more = 2;\n")
    assert files.content_hash(fmap, fmap.features[0]) != h2, "and a file the helper imports"
    outside = tmp_path / "outside.ts"
    outside.write_text("x")
    spec.write_text("import { x } from '../../../outside';\n")
    h3 = files.content_hash(fmap, fmap.features[0])
    outside.write_text("y")
    assert files.content_hash(fmap, fmap.features[0]) == h3, "nothing outside the folder is read"


@pytest.mark.parametrize("named, source", [("x.js", "x.ts"), ("x.js", "x.tsx"), ("x.jsx", "x.tsx"),
                                           ("x.mjs", "x.mts"), ("x.cjs", "x.cts")])
def test_content_hash_follows_a_helper_named_by_what_it_compiles_to(tmp_path, named, source):
    """``./x.js`` names ``x.ts`` in an ES module spec: editing it starts the walk over. A
    real file of that name is the one imported, whatever source lies next to it."""
    f = _folder(tmp_path)
    fmap = files.load_folder(f)
    specs = f / "specs"
    (specs / "home.spec.ts").write_text(f"import {{ open }} from './{named}';\n")
    (specs / source).write_text("export const open = 1;\n")
    h1 = files.content_hash(fmap, fmap.features[0])
    (specs / source).write_text("export const open = 2;\n")
    assert files.content_hash(fmap, fmap.features[0]) != h1, "editing the source changes the walk"
    (specs / named).write_text("export const open = 3;\n")
    h2 = files.content_hash(fmap, fmap.features[0])
    (specs / source).write_text("export const open = 4;\n")
    assert files.content_hash(fmap, fmap.features[0]) == h2, "the real file is the one imported"
    (specs / named).write_text("export const open = 5;\n")
    assert files.content_hash(fmap, fmap.features[0]) != h2


# ── a key given twice, and what git's union merge leaves ─────────────────────

def test_a_key_given_twice_is_refused_in_every_file_of_the_folder(tmp_path):
    cases = [
        (FEATURES.replace("    title: Home opens\n", "    title: Home opens\n    title: Home shows\n"),
         TARGET, "features.yaml", "features[0].title", "lines 4 and 5"),
        (FEATURES + "schema: 1\n", TARGET, "features.yaml", "schema", "lines 1 and 7"),
        (FEATURES, TARGET + "env: {A: x, A: y}\n", "targets/web.yaml", "env.A", "lines 3 and 3"),
        (FEATURES, TARGET + "env: {A: x, \"A\": y}\n", "targets/web.yaml", "env.A", "given twice"),
    ]
    for i, (features, target, file, key, words) in enumerate(cases):
        with pytest.raises(files.FeatureMapError) as exc:
            files.load_folder(_folder(tmp_path / str(i), features, target))
        assert (exc.value.file, exc.value.key) == (file, key), (i, str(exc.value))
        assert words in exc.value.problem, (i, exc.value.problem)


def test_anchors_merge_keys_and_equal_keys_of_two_mappings_still_load(tmp_path):
    """Only one mapping giving a key twice is refused: an override of a ``<<`` key, an alias
    used twice and the same key in sibling mappings are valid YAML."""
    target = TARGET + ("start_states:\n  a: &a {fixture: x.json, to: home}\n  b: *a\n"
                       "  c: {<<: *a, to: chat}\n")
    states = files.load_folder(_folder(tmp_path, target=target)).targets["web"].start_states
    assert (states["b"].to, states["c"].to, states["c"].fixture) == ("home", "chat", "x.json")


REPO = Path(__file__).resolve().parents[2]
LIST = ".swarmai/features/features.yaml"


def _git(repo: Path, *args: str, ok: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    p = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        *args], capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0 or not ok, p.stdout + p.stderr
    return p


def _walk(name: str) -> str:
    return (f"  - id: {name}\n    title: The {name} walk\n    reach: Open {name}\n"
            f"    expect: {name} shows\n    target: app\n    owns:\n      - desktop/src/{name}/\n"
            f"    spec: specs/{name}.spec.ts\n")


@pytest.fixture
def two_branches(tmp_path):
    """This repository's own feature folder and .gitattributes in a new git repository, and
    ``edit(branch, change)``: a branch off main that rewrites the list with *change*."""
    repo = tmp_path / "repo"
    shutil.copytree(REPO / ".swarmai" / "features", repo / ".swarmai" / "features")
    shutil.copy(REPO / ".gitattributes", repo / ".gitattributes")
    for name in ("alpha", "beta"):
        (repo / f".swarmai/features/specs/{name}.spec.ts").write_text("// spec\n")
    _git(repo.parent, "init", "-q", "-b", "main", str(repo))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")

    def edit(branch: str, change) -> None:
        _git(repo, "checkout", "-q", "-b", branch, "main")
        text = (repo / LIST).read_text(encoding="utf-8")
        assert change(text) != text
        (repo / LIST).write_text(change(text), encoding="utf-8")
        _git(repo, "commit", "-qam", branch)
    return repo, edit


@pytest.mark.parametrize("how", ["merge", "rebase"])
def test_two_branches_that_each_append_a_walk_join_cleanly(two_branches, how):
    repo, edit = two_branches
    before = [f.id for f in files.load_folder(repo / ".swarmai/features").features]
    edit("alpha", lambda t: t + _walk("alpha"))
    edit("beta", lambda t: t + _walk("beta"))
    _git(repo, *(("merge", "-q", "--no-edit", "alpha") if how == "merge" else ("rebase", "-q", "alpha")))
    joined = files.load_folder(repo / ".swarmai/features")
    assert sorted(f.id for f in joined.features) == sorted([*before, "alpha", "beta"])
    assert joined.feature("alpha").owns == ("desktop/src/alpha",)
    assert joined.feature("beta").owns == ("desktop/src/beta",)


def test_two_branches_that_rewrite_one_line_leave_a_list_the_reader_refuses(two_branches):
    repo, edit = two_branches
    index = len(files.load_folder(repo / ".swarmai/features").features) - 1
    for branch in ("alpha", "beta"):
        def rewrite(text: str, branch=branch) -> str:
            head, _, tail = text.rpartition("    expect: ")
            return f"{head}    expect: what {branch} says\n{tail.partition(chr(10))[2]}"
        edit(branch, rewrite)
    _git(repo, "merge", "-q", "--no-edit", "alpha")      # git itself sees no conflict
    with pytest.raises(files.FeatureMapError) as exc:
        files.load_folder(repo / ".swarmai/features")
    assert exc.value.file == "features.yaml" and exc.value.key == f"features[{index}].expect"
    assert "given twice" in exc.value.problem


def test_two_walks_that_share_a_long_run_of_lines_never_join_silently(two_branches):
    """The union keeps a run of four or more lines both sides added only once, so two new walks with
    the same target and owned paths come out interleaved: refused, never read as one walk
    with the other's lines. What makes sure of it is that a walk ends with its spec (or run):
    the walk whose end was moved away has none (test_feature_list_loads.py holds that)."""
    repo, edit = two_branches
    shared = "    owns:\n      - a/\n      - b/\n      - c/\n"
    for name in ("alpha", "beta"):
        walk = _walk(name).replace(f"    owns:\n      - desktop/src/{name}/\n", shared)
        edit(name, lambda t, walk=walk: t + walk)
    _git(repo, "merge", "-q", "--no-edit", "alpha")
    with pytest.raises(files.FeatureMapError) as exc:
        files.load_folder(repo / ".swarmai/features")
    assert exc.value.file == "features.yaml"
