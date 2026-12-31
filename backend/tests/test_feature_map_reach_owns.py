"""Feature Map reach with a target's ``ignore`` and a feature's ``owns`` (design
2026-11-23-feature-map-replay-conditions §3; requirements R1-R5, R8)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.feature_map import files, reach

REL = ".swarmai/features"


def _folder(tmp_path: Path, targets: dict[str, str], features: str, schema: int = 2) -> Path:
    f = tmp_path / ".swarmai" / "features"
    (f / "targets").mkdir(parents=True, exist_ok=True)
    (f / "specs").mkdir(exist_ok=True)
    for tid, body in targets.items():
        (f / "targets" / f"{tid}.yaml").write_text(body)
    (f / "features.yaml").write_text(f"schema: {schema}\nfeatures:\n{features}")
    return f


def _web(tmp_path: Path, owns_chat: str = "[app/pages/chat/]") -> files.FeatureMap:
    """One web target over app/ and api/, three features: chat owns its page, settings
    owns its page and route, home owns nothing."""
    for d in ("app/pages/chat", "app/pages/settings", "app/shell", "api/routes", "app/tests"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    (tmp_path / "api/routes/settings.py").write_text("")
    f = _folder(tmp_path, {
        "app": "id: app\nkind: command\nroot: app/\npaths: [api/]\n"
               "ignore: [\"app/tests/**\", \"**/*.md\"]\n"},
        f"  - {{id: chat-a1, title: Chat, target: app, run: [\"true\"], owns: {owns_chat}}}\n"
        "  - {id: settings-b2, title: Settings, target: app, run: [\"true\"],"
        " owns: [app/pages/settings/, api/routes/settings.py]}\n"
        "  - {id: home-c3, title: Home, target: app, run: [\"true\"]}\n")
    return files.load_folder(f)


def test_owns_narrows_only_when_every_path_is_owned(tmp_path):
    fmap = _web(tmp_path)
    # R2.1: an owned path selects its owner and the feature that owns nothing
    a = reach.affected(fmap, ["app/pages/chat/Chat.tsx"], root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1", "home-c3"]
    assert a["why"]["chat-a1"] == "it owns app/pages/chat/Chat.tsx"
    # two owned paths of two features: both, never the third owner-less path's rule
    a = reach.affected(fmap, ["app/pages/chat/Chat.tsx", "api/routes/settings.py"],
                       root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1", "settings-b2", "home-c3"]
    a = reach.affected(fmap, ["api/routes/settings.py"], root=tmp_path, folder_rel=REL)
    assert a["features"] == ["settings-b2", "home-c3"]
    # R2.2: a path no feature owns (the shell) selects every feature of the target
    a = reach.affected(fmap, ["app/pages/chat/Chat.tsx", "app/shell/App.tsx"],
                       root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1", "settings-b2", "home-c3"]
    assert a["why"]["settings-b2"] == "app/shell/App.tsx is owned by no feature of app"


def test_a_target_reached_through_needs_selects_all_its_features(tmp_path):
    # R2.3: web needs api; an api change reaches web, and every web feature, owned or not
    for d in ("web/chat", "web/other"):
        (tmp_path / d).mkdir(parents=True)
    f = _folder(tmp_path, {
        "web": "id: web\nkind: command\nroot: web/\nneeds: [api]\n",
        "api": "id: api\nkind: command\nroot: api/\n"},
        "  - {id: chat-a1, title: Chat, target: web, run: [\"true\"], owns: [web/chat/]}\n"
        "  - {id: other-d4, title: Other, target: web, run: [\"true\"], owns: [web/other/]}\n"
        "  - {id: api-b2, title: API, target: api, run: [\"true\"]}\n")
    fmap = files.load_folder(f)
    a = reach.affected(fmap, ["api/main.py"], root=tmp_path, folder_rel=REL)
    assert a["targets"] == ["api", "web"] and a["features"] == ["chat-a1", "other-d4", "api-b2"]
    # also when web is reached directly at the same time by a path only chat owns
    a = reach.affected(fmap, ["api/main.py", "web/chat/x.ts"], root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1", "other-d4", "api-b2"]
    # without the api change, the owned path narrows to its owner
    a = reach.affected(fmap, ["web/chat/x.ts"], root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1"]


def _core(tmp_path: Path) -> files.FeatureMap:
    """Two targets; app has a core (home), tool has none. chat's walk imports a helper."""
    for d in ("app/pages/chat", "app/pages/settings", "tool"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    specs = tmp_path / REL / "specs"
    specs.mkdir(parents=True)
    (specs / "chat.spec.ts").write_text("import { open } from './chat-helpers';\n")
    (specs / "set.spec.ts").write_text("// my-chat-helpers-old is another file\ntest('a', { tag: '@start:full' });\n")
    (specs / "home.spec.ts").write_text("// home\n")
    f = _folder(tmp_path, {
        "app": "id: app\nkind: web\nroot: app/\npaths: [api/]\nstart_states:\n"
               "  full: {setup: [[python3, \"{checkout}/.swarmai/features/fixtures/full/seed.py\"]]}\n",
        "tool": "id: tool\nkind: command\nroot: tool/\n"},
        "  - {id: chat-a1, title: Chat, target: app, spec: specs/chat.spec.ts, owns: [app/pages/chat/]}\n"
        "  - {id: set-b2, title: Settings, target: app, spec: specs/set.spec.ts, owns: [app/pages/settings/]}\n"
        "  - {id: home-c3, title: Home, target: app, spec: specs/home.spec.ts, owns: [app/pages/home/, \"**\"]}\n"
        "  - {id: tool-d4, title: Tool, target: tool, run: [\"true\"], owns: [tool/a/]}\n"
        "  - {id: tool-e5, title: Tool 2, target: tool, run: [\"true\"], owns: [tool/b/]}\n")
    return files.load_folder(f)


def _of(fmap, tmp_path, *paths):
    return reach.affected(fmap, paths, root=tmp_path, folder_rel=REL)["features"]


def test_a_path_without_an_owner_replays_the_core_not_everything(tmp_path):
    fmap = _core(tmp_path)
    assert _of(fmap, tmp_path, "app/shell/App.tsx") == ["home-c3"]
    assert _of(fmap, tmp_path, "api/main.py", "app/pages/chat/Chat.tsx") == ["chat-a1", "home-c3"]
    # an owned path replays its owner only: the core is for what nobody owns
    assert _of(fmap, tmp_path, "app/pages/chat/Chat.tsx") == ["chat-a1"]
    # a target without a core replays everything for it, as before; one target's core is not another's
    assert _of(fmap, tmp_path, "tool/c/x.go") == ["tool-d4", "tool-e5"]


def test_a_file_the_walks_share_replays_the_core_and_the_walks_that_use_it(tmp_path):
    fmap = _core(tmp_path)
    (tmp_path / REL / "specs/chat-helpers.ts").write_text("import { x } from './deep';\n")
    (tmp_path / REL / "specs/deep.ts").write_text("export const x = 1;\n")
    # tool has no core: every one of its features, whatever app has
    tool = ["tool-d4", "tool-e5"]
    assert _of(fmap, tmp_path, f"{REL}/specs/chat-helpers.ts") == ["chat-a1", "home-c3", *tool]
    assert _of(fmap, tmp_path, f"{REL}/specs/deep.ts") == ["chat-a1", "home-c3", *tool]
    # the script that fills a start state, and its data: the walks that start there
    for name in ("seed.py", "rows.json"):
        assert _of(fmap, tmp_path, f"{REL}/fixtures/full/{name}") == ["set-b2", "home-c3", *tool]
    assert _of(fmap, tmp_path, f"{REL}/fixtures/model/replies.json") == ["home-c3", *tool]
    assert _of(fmap, tmp_path, f"{REL}/specs/chat.spec.ts") == ["chat-a1"]


def test_a_changed_target_file_replays_its_core_and_what_needs_it(tmp_path):
    fmap = _core(tmp_path)
    assert _of(fmap, tmp_path, f"{REL}/targets/app.yaml") == ["home-c3"]
    assert _of(fmap, tmp_path, f"{REL}/targets/tool.yaml") == ["tool-d4", "tool-e5"]
    # with an owned path too: the owner beside the core, or everything without a core
    assert _of(fmap, tmp_path, f"{REL}/targets/app.yaml", "app/pages/chat/x.tsx") == ["chat-a1", "home-c3"]
    for owned in ("a", "b"):
        (tmp_path / "tool" / owned).mkdir()
    assert _of(fmap, tmp_path, f"{REL}/targets/tool.yaml", "tool/a/x.go") == ["tool-d4", "tool-e5"]
    p = tmp_path / REL / "targets/tool.yaml"
    p.write_text(p.read_text() + "needs: [app]\n")
    assert _of(files.load_folder(tmp_path / REL), tmp_path, f"{REL}/targets/app.yaml") == ["home-c3", "tool-d4", "tool-e5"]


def test_moved_code_still_replays_the_walk_whose_prefix_went_missing(tmp_path):
    fmap = _core(tmp_path)
    y = tmp_path / REL / "features.yaml"
    y.write_text(y.read_text().replace("owns: [app/pages/chat/]", "owns: [app/pages/chat/, app/pages/chat-old/]"))
    assert _of(files.load_folder(y.parent), tmp_path, "app/chat-new/x.tsx") == ["chat-a1", "home-c3"]
    assert _of(fmap, tmp_path, "app/chat-new/x.tsx") == ["home-c3"]


def test_the_shell_of_this_repositorys_app_replays_a_message(tmp_path):
    """The walk that looks at every page is never the only one for what every page stands on."""
    repo = Path(__file__).resolve().parents[2]
    fmap = files.load_folder(repo / REL)
    # one walk: every more one runs for each such change and says nothing of the page it is about
    assert [f.id for f in fmap.features if reach.REST in f.owns] == ["chat-send-stream-h4kw"]
    for path in ("desktop/src/services/api.ts", "desktop/package.json", "backend/core/prompt_builder.py"):
        assert (repo / path).exists(), path
        assert reach.affected(fmap, [path], root=repo, folder_rel=REL)["features"] == ["chat-send-stream-h4kw"], path
    # the walks that were in the core with it run for what they open
    for walk, path in (("chat-tab-draft-nfu9", "desktop/src/pages/chat/components/SessionTabBar.tsx"),
                       ("chat-stop-p9ds", "backend/core/turn_stop.py"),
                       ("api-health-q56c", "backend/core/readiness_sampler.py"),
                       ("outputs-file-beside-r7cp", "desktop/src/components/places/PageCanvas.tsx")):
        assert (repo / path).exists(), path
        assert reach.affected(fmap, [path], root=repo, folder_rel=REL)["features"] == [walk], path
    assert not [f.id for f in fmap.features if not f.owns]          # it would run for every change
    for path in ("desktop/src/components/layout/ThreeColumnLayout.tsx", "desktop/src/components/look/index.ts",
                 "desktop/src/components/places/kit.tsx", "desktop/src/index.css", "desktop/src/App.tsx",
                 "backend/main.py"):
        got = set(reach.affected(fmap, [path], root=repo, folder_rel=REL)["features"])
        assert "chat-send-stream-h4kw" in got and len(got) < 25, (path, got)
    got = reach.affected(fmap, [f"{REL}/fixtures/inbox_auto/seed.py"], root=repo, folder_rel=REL)["features"]
    assert "bots-inbox-by-itself-w5ne" in got and "canvas-search-r8md" not in got


def test_a_page_of_this_repositorys_app_is_looked_at_alone():
    """A change to one page looks at that page's views; what every page stands on is looked at
    where the small window's fault was, Bots, and not everywhere."""
    repo = Path(__file__).resolve().parents[2]
    fmap = files.load_folder(repo / REL)
    fits = {f.id for f in fmap.features if f.id.startswith("page-fit-")}
    c = "desktop/src/components"
    for paths, place in ((("bots/HomePage.tsx", "inbox/parts.tsx", "look/look.css", "places/kit.tsx", "places/place.css",
                           "layout/ThreeColumnLayout.tsx", "../index.css"), "bots"),
                         (("places/brain/BrainMap.tsx",), "brain"), (("places/outputs/Cards.tsx",), "outputs"),
                         (("places/chats/DayList.tsx",), "chats"), (("places/needs/Hero.tsx",), "needs"),
                         (("settings/AllowPage.tsx", "../pages/eval/GuideTab.tsx"), "settings"),
                         (("swarm-out/home/home.css",), "swarm-out")):
        for p in paths:
            path = f"{c}/{p}".replace("components/../", "")
            assert (repo / path).exists(), path
            got = set(reach.affected(fmap, [path], root=repo, folder_rel=REL)["features"]) & fits
            assert [g.startswith(f"page-fit-{place}-") for g in got] == [True], (path, got)
    # a part in the shell's folder that only one page draws is looked at there
    for part, place in (("LibraryTree", "brain"), ("StarterMaterial", "brain"), ("needYouParts", "needs"),
                        ("SettingsRail", "settings"), ("UsageOverlay", "settings")):
        got = reach.affected(fmap, [f"{c}/layout/{part}.tsx"], root=repo, folder_rel=REL)["features"]
        assert [g for g in got if g.startswith(f"page-fit-{place}-")], (part, got)
    assert len(fits) == 7
    # what they share is theirs: a change to the helper looks at every page
    got = set(reach.affected(fmap, [f"{REL}/specs/page-fit-helpers.ts"], root=repo, folder_rel=REL)["features"])
    assert fits <= got


def test_this_repositorys_walks_go_the_main_way_once():
    """No walk goes round windows, themes, zooms or languages, and the few that are about the
    window's size say why."""
    specs = sorted((Path(__file__).resolve().parents[2] / REL / "specs").glob("*.ts"))
    text = {p.name: p.read_text(encoding="utf-8") for p in specs}
    tagged = {n for n, t in text.items() if "'@small'" in t}
    fits = {n for n in text if n.startswith("page-fit-") and n.endswith(".spec.ts")}
    # the walks that found a real fault of the small window, and few others
    assert fits | {"run-popup-changes-n5xw.spec.ts", "first-run-setup-q8rx.spec.ts"} <= tagged
    assert len(fits) == 7 and len(tagged - fits) <= 5
    assert not [n for n in tagged if not re.search(r"// @small: \S", text[n])]
    loop = re.compile(r"for \(const [^)]*\b(theme|dark|zoom|wide|width|viewport|window|lang|language|locale)s?\b", re.I)
    assert not [n for n, t in text.items() if loop.search(t)
                and n != "chat-what-swarm-sees-t4vk.spec.ts"]           # rewritten in a change of its own
    assert not [n for n, t in text.items() if "setViewportSize" in t]


def test_the_core_is_never_listed_as_a_missing_path(tmp_path):
    a = reach.affected(_core(tmp_path), ["app/shell/App.tsx"], root=tmp_path, folder_rel=REL)
    assert {"feature": "home-c3", "path": "**"} not in a["stale"]


def test_ignore_drops_a_path_and_lists_it(tmp_path):
    fmap = _web(tmp_path)
    # R1.1: an ignored path reaches nothing and is listed
    a = reach.affected(fmap, ["app/tests/test_chat.py", "app/pages/chat/README.md"],
                       root=tmp_path, folder_rel=REL)
    assert a["targets"] == [] and a["features"] == []
    assert a["ignored"] == ["app/pages/chat/README.md", "app/tests/test_chat.py"]
    assert a["unplaced"] == []
    # an ignored path beside a real change does not widen or narrow it
    a = reach.affected(fmap, ["app/tests/x.py", "app/pages/chat/Chat.tsx"],
                       root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1", "home-c3"] and a["ignored"] == ["app/tests/x.py"]


def test_a_path_every_root_target_ignores_is_ignored_not_unplaced(tmp_path):
    # R1.2: a repo-root target that ignores docs: a doc change is ignored, not unplaced
    f = _folder(tmp_path, {
        "whole": "id: whole\nkind: command\nignore: [\"docs/**\"]\n"},
        "  - {id: whole-c3, title: Whole, target: whole, run: [\"true\"]}\n")
    fmap = files.load_folder(f)
    a = reach.affected(fmap, ["docs/guide.md"], root=tmp_path, folder_rel=REL)
    assert a["ignored"] == ["docs/guide.md"] and a["unplaced"] == [] and a["targets"] == []
    a = reach.affected(fmap, ["src/main.go"], root=tmp_path, folder_rel=REL)
    assert a["unplaced"] == ["src/main.go"] and a["targets"] == ["whole"]


def test_a_stale_prefix_falls_back_to_the_whole_target(tmp_path):
    # R3.1: chat's owned folder was moved away: chat owns nothing, so it is always selected
    fmap = _web(tmp_path, owns_chat="[app/pages/chat-old/]")
    a = reach.affected(fmap, ["api/routes/settings.py"], root=tmp_path, folder_rel=REL)
    assert a["stale"] == [{"feature": "chat-a1", "path": "app/pages/chat-old"}]
    assert a["features"] == ["chat-a1", "settings-b2", "home-c3"]
    # and the moved code itself, owned by nobody now, selects every feature
    a = reach.affected(fmap, ["app/pages/chat/Chat.tsx"], root=tmp_path, folder_rel=REL)
    assert a["features"] == ["chat-a1", "settings-b2", "home-c3"]


def test_the_rules_do_not_depend_on_a_language(tmp_path):
    # R8.1: a command target over a Go-style tree, with the same declarations
    for d in ("cmd/serve", "internal/store", "internal/api"):
        (tmp_path / d).mkdir(parents=True)
    f = _folder(tmp_path, {
        "cli": "id: cli\nkind: command\nroot: \"\"\npaths: [cmd/, internal/]\n"
               "ignore: [\"**/*_test.go\"]\n"},
        "  - {id: serve-a1, title: Serve, target: cli, run: [\"true\"], owns: [cmd/serve/]}\n"
        "  - {id: store-b2, title: Store, target: cli, run: [\"true\"], owns: [internal/store/]}\n")
    fmap = files.load_folder(f)
    a = reach.affected(fmap, ["internal/store/db.go", "internal/store/db_test.go"],
                       root=tmp_path, folder_rel=REL)
    assert a["features"] == ["store-b2"] and a["ignored"] == ["internal/store/db_test.go"]
    a = reach.affected(fmap, ["internal/api/h.go"], root=tmp_path, folder_rel=REL)
    assert a["features"] == ["serve-a1", "store-b2"]


def test_owns_is_not_part_of_the_walk_identity(tmp_path):
    fmap = _web(tmp_path)
    before = files.content_hash(fmap, fmap.feature("chat-a1"))
    # R4.1: tuning owns keeps the hash
    fmap2 = _web(tmp_path, owns_chat="[app/pages/chat/, app/shell/]")
    assert files.content_hash(fmap2, fmap2.feature("chat-a1")) == before
    # R4.2: any other field changes it
    text = (tmp_path / REL / "features.yaml").read_text().replace("title: Chat,", "title: Chats,")
    (tmp_path / REL / "features.yaml").write_text(text)
    fmap3 = files.load_folder(tmp_path / REL)
    assert files.content_hash(fmap3, fmap3.feature("chat-a1")) != before


@pytest.mark.parametrize("where", ["owns", "ignore"])
def test_the_new_fields_need_schema_2(tmp_path, where):
    # R5.1: schema 1 with a schema-2 field is refused naming the field and schema 2
    target = "id: app\nkind: command\nroot: app/\n" + ("ignore: [x/]\n" if where == "ignore" else "")
    feature = ("  - {id: a-a1, title: A, target: app, run: [\"true\"]"
               + (", owns: [app/]}\n" if where == "owns" else "}\n"))
    f = _folder(tmp_path, {"app": target}, feature, schema=1)
    with pytest.raises(files.FeatureMapError) as e:
        files.load_folder(f)
    assert e.value.key.endswith(where) and "needs schema: 2" in e.value.problem
    # R5.2: the same folder reads at schema 2, and schema 1 without the fields reads too
    _folder(tmp_path, {"app": target}, feature, schema=2)
    assert files.load_folder(f).feature("a-a1")
    _folder(tmp_path, {"app": "id: app\nkind: command\nroot: app/\n"},
            "  - {id: a-a1, title: A, target: app, run: [\"true\"]}\n", schema=1)
    assert files.load_folder(f).feature("a-a1").owns == ()
    # a schema newer than this reader is still refused as newer
    _folder(tmp_path, {"app": "id: app\nkind: command\n"},
            "  - {id: a-a1, title: A, target: app, run: [\"true\"]}\n", schema=3)
    with pytest.raises(files.FeatureMapError, match="newer"):
        files.load_folder(f)


def test_glob_match():
    assert reach.glob_match("**/*.md", "README.md")
    assert reach.glob_match("**/*.md", "a/b/c.md")
    assert not reach.glob_match("**/*.md", "a/b/c.mdx")
    assert reach.glob_match("app/tests/**", "app/tests/a/b.py")
    assert not reach.glob_match("app/tests/**", "app/tests")      # a trailing ** is what is under it
    assert reach.glob_match("**", "x") and reach.glob_match("a/**/b", "a/b")
    assert not reach.glob_match("app/tests/**", "app/testsx/b.py")
    assert reach.glob_match("a/*/c.py", "a/b/c.py") and not reach.glob_match("a/*/c.py", "a/b/x/c.py")
    assert reach.glob_match("docs", "docs/x.md") and not reach.glob_match("docs", "docsx/y")


def test_a_planted_glob_cannot_stall_the_match():
    import time
    path = "/".join(["d"] * 40) + "/y"
    t0 = time.monotonic()
    for pattern in ("/".join(["**"] * 30) + "/x", "*a*a*a*a*a*a*a*a*a*a*b"):
        assert not reach.glob_match(pattern, path)
        assert not reach.glob_match(pattern, "a" * 60)
    assert time.monotonic() - t0 < 0.5


def test_ignore_is_bounded(tmp_path):
    many = "[" + ", ".join(f"\"p{i}/**\"" for i in range(51)) + "]"
    f = _folder(tmp_path, {"app": f"id: app\nkind: command\nignore: {many}\n"},
                "  - {id: a-a1, title: A, target: app, run: [\"true\"]}\n")
    with pytest.raises(files.FeatureMapError, match="at most 50"):
        files.load_folder(f)
    _folder(tmp_path, {"app": "id: app\nkind: command\nignore: [\"" + "a" * 201 + "\"]\n"},
            "  - {id: a-a1, title: A, target: app, run: [\"true\"]}\n")
    with pytest.raises(files.FeatureMapError, match="longer than 200"):
        files.load_folder(f)
