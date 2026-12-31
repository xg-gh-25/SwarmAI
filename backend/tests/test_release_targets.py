"""Release targets and their installer gate (design 2026-10-24-swarmai-usable-by-anyone
§3.1, §5.1, §7 r14).

- release.yml builds macOS arm64 / x64, Windows x64 and Linux x64 (AppImage) through the one
  developer build path (build-backend.sh -> npm run build -> tauri-build.sh) and runs
  scripts/verify_installer.sh on each installer: in its own job, macOS arm64 in its build job
  (one runner of the kind GitHub is short of). It publishes nothing.
- release-publish.yml makes a release public only from a release.yml run that passed as a whole
  on the tag's commit, whichever of the two came last (find-prepared-release.sh).
- collect-installer.sh gives each target's files unique names (both macOS builds would ship a
  SwarmAI.app.tar.gz).
- verify_installer.sh reads install-manifest.json without python/jq (awk) the same way the
  build writes it, and deploys the way runtime_deploy.rs does (pointer file `current`).
- utils/runtime_paths uses the Rust runtime root on Windows.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / ".github" / "workflows" / "release.yml"
VERIFY = ROOT / "scripts" / "verify_installer.sh"
PUBLISH_WF = ROOT / ".github" / "workflows" / "release-publish.yml"
COLLECT = ROOT / ".github" / "scripts" / "collect-installer.sh"
TARGETS = {"macos-arm64", "macos-x64", "windows-x64", "linux-x64"}


def _wf(path=WF):
    return yaml.safe_load(path.read_text())


def test_four_targets_build_through_the_developer_path():
    build = _wf()["jobs"]["build"]
    legs = {i["name"]: i for i in build["strategy"]["matrix"]["include"]}
    assert set(legs) == TARGETS
    assert legs["linux-x64"]["bundles"] == "appimage"
    assert legs["macos-x64"]["target"] == "x86_64-apple-darwin"
    runs = "\n".join(s.get("run", "") for s in build["steps"])
    for cmd in ("bash scripts/build-backend.sh", "npm run build",
                "bash scripts/tauri-build.sh --target ${{ matrix.target }}"):
        assert cmd in runs
    assert "build:all" not in runs   # one path for every target


def test_every_installer_is_verified_and_a_failure_fails_the_run():
    jobs = _wf()["jobs"]
    verify = jobs["verify"]
    assert {i["name"] for i in verify["strategy"]["matrix"]["include"]} == TARGETS - {"macos-arm64"}
    assert "scripts/verify_installer.sh" in "\n".join(s.get("run", "") for s in verify["steps"])
    own = {s["name"]: s for s in jobs["build"]["steps"] if s.get("if") == "matrix.name == 'macos-arm64'"}
    assert any("scripts/verify_installer.sh --dmg" in s["run"] for s in own.values())
    # nothing here may pass over a failed target: the run's own success is what publishes
    assert not any(j.get("continue-on-error") or "if" in j for j in jobs.values())
    assert not any(s.get("continue-on-error") for j in jobs.values() for s in j.get("steps", []))


def test_a_release_asks_for_one_macos_arm64_runner():
    """GitHub leaves about one request in four for this runner without one (15 minutes each)."""
    jobs = _wf()["jobs"]
    asked = [n for n, j in jobs.items() for leg in (j.get("strategy", {}).get("matrix", {}).get("include") or [{}])
             if leg.get("os", j.get("runs-on")) == "macos-latest"]
    assert asked == ["build"]
    assert jobs["ci"]["with"] == {"skip_macos": True}
    ci = _wf(ROOT / ".github" / "workflows" / "ci.yml")
    assert ci[True]["workflow_call"]["inputs"]["skip_macos"]["default"] is False
    mac = ci["jobs"]["backend-macos"]
    assert mac["if"] == "${{ !inputs.skip_macos }}"
    # the same tests, on the runner the build already has, without the signing identity
    bvt = next(s["run"] for s in mac["steps"] if "run_bvt.sh" in s.get("run", ""))
    steps = jobs["build"]["steps"]
    names = [s.get("name") for s in steps]
    mine = next(s for s in steps if s.get("run") == bvt)
    assert mine["if"] == "matrix.name == 'macos-arm64'" and mine["env"] == {"SWARMAI_SIGNING_IDENTITY": ""}
    assert names.index("Upload installer") < names.index("Remove the signing keychain (macOS)") < steps.index(mine)


def test_collect_renames_macos_bundles_per_arch(tmp_path):
    for name, arch in (("macos-arm64", "aarch64"), ("macos-x64", "x64")):
        b = tmp_path / name / "bundle"
        (b / "dmg").mkdir(parents=True)
        (b / "macos").mkdir()
        (b / "dmg" / f"SwarmAI_1.0.0_{arch}.dmg").write_text("d")
        (b / "macos" / "SwarmAI.app.tar.gz").write_text("t")
        (b / "macos" / "SwarmAI.app.tar.gz.sig").write_text("s")
        out = tmp_path / name / "out"
        subprocess.run(["bash", str(COLLECT), name, "1.0.0", str(b), str(out)], check=True,
                       capture_output=True)
        assert sorted(p.name for p in out.iterdir()) == sorted([
            f"SwarmAI_1.0.0_{arch}.dmg", f"SwarmAI_1.0.0_{arch}.app.tar.gz",
            f"SwarmAI_1.0.0_{arch}.app.tar.gz.sig"])


def test_collect_fails_without_the_installer(tmp_path):
    (tmp_path / "appimage").mkdir()
    r = subprocess.run(["bash", str(COLLECT), "linux-x64", "1.0.0", str(tmp_path), str(tmp_path / "o")],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "AppImage" in r.stderr


def _manifest_lines_fn() -> str:
    text = VERIFY.read_text()
    start = text.index("manifest_lines() {")
    return text[start:text.index("\n}\n", start) + 3]


def test_verify_reads_the_manifest_the_build_writes(tmp_path):
    stage = tmp_path / "stage" / "python-backend"
    (stage / "_internal").mkdir(parents=True)
    (stage / "SwarmAI-Agent").write_text("bin")       # the executable the writer requires
    (stage / "_internal" / "lib.so").write_text("lib")
    res = tmp_path / "res"
    res.mkdir()
    (res / "seed.db").write_text("db")
    # the manifest lists the resources the bundle config maps (seed.db: the release overlay)
    (tmp_path / "src-tauri").mkdir()
    (tmp_path / "src-tauri" / "tauri.bundle.conf.json").write_text(
        json.dumps({"bundle": {"resources": {"../res/seed.db": "seed.db"}}}))
    subprocess.run([sys.executable, str(ROOT / "desktop" / "scripts" / "write_install_manifest.py"),
                    str(tmp_path / "stage"), str(res), "1.2.3", "x86_64-unknown-linux-gnu"], check=True)
    manifest = tmp_path / "stage" / "install-manifest.json"
    want = {f"{f['sha256']}  {f['path']}" for f in json.loads(manifest.read_text())["files"]}
    out = subprocess.run(["bash", "-c", _manifest_lines_fn() + f'\nmanifest_lines "{manifest}"'],
                         capture_output=True, text=True, check=True).stdout
    assert set(out.split("\n")) - {""} == want and len(want) == 3


def test_verify_deploys_with_a_pointer_file_like_the_app():
    text = VERIFY.read_text()
    assert "ln -s" not in text
    assert "printf '%s' \"$VERSION\" > \"$RT_ROOT/current\"" in text
    assert 'RT_ROOT="$TEST_LOCALAPPDATA/SwarmAI/runtime"' in text   # Windows root, as in Rust


def test_windows_runtime_root_matches_rust(monkeypatch, tmp_path):
    from utils import runtime_paths as rp
    monkeypatch.setattr(rp.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert rp.runtime_root() == tmp_path / "SwarmAI" / "runtime"


def test_the_whole_release_is_built_and_verified_every_night_from_main():
    # The four-platform build and the clean-machine install run only in this workflow, so
    # without a nightly run a platform's packaging break surfaced on release day.
    assert [c["cron"] for c in _wf()[True]["schedule"]] == ["0 19 * * *"]


def test_the_grammar_download_is_cached_per_target_and_library_version():
    steps = _wf()["jobs"]["build"]["steps"]
    names = [s.get("name") or s.get("uses") for s in steps]
    where = names.index("Where the grammar cache is")
    cache = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/cache@"))
    assert where < cache < names.index("Build Python backend")
    assert steps[cache]["with"] == {
        "path": "${{ steps.grammars.outputs.dir }}",
        "key": "tree-sitter-grammars-${{ matrix.target }}-${{ steps.grammars.outputs.version }}"}
    assert "Path(t.cache_dir()).parent" in steps[where]["run"]   # the dir the bundler reuses


# ── going public without a session ──────────────────────────────────────────────

PUBLISH = ROOT / ".github" / "scripts" / "publish-release.sh"

FAKE_GH = r"""#!/usr/bin/env bash
# gh as the publish step uses it: `release view <tag> --json assets --jq ...` prints the
# draft's assets as "<name> <digest>" lines from $FAKE_ASSETS; `release edit` is recorded.
echo "$*" >> "$FAKE_LOG"
if [ "$1 $2" = "release view" ]; then cat "$FAKE_ASSETS"; exit 0; fi
if [ "$1 $2" = "release edit" ]; then
  while [ $# -gt 0 ]; do [ "$1" = "--notes-file" ] && cp "$2" "$FAKE_BODY"; shift; done
  exit 0
fi
exit 3
"""


def _publish(tmp_path, notes: str | None, on_release: dict[str, bytes] | None = None):
    import hashlib
    files = tmp_path / "release"
    files.mkdir()
    built = {"SwarmAI_9.9.9_x64.dmg": b"dmg", "latest.json": b"{}"}
    for name, data in built.items():
        (files / name).write_bytes(data)
    on_release = built if on_release is None else on_release
    (tmp_path / "assets").write_text("".join(
        f"{n} sha256:{hashlib.sha256(d).hexdigest()}\n" for n, d in on_release.items()))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(FAKE_GH)
    (bindir / "gh").chmod(0o755)
    notes_file = tmp_path / "v9.9.9.md"
    if notes is not None:
        notes_file.write_text(notes)
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "FAKE_LOG": str(tmp_path / "log"),
           "FAKE_ASSETS": str(tmp_path / "assets"), "FAKE_BODY": str(tmp_path / "body")}
    r = subprocess.run(["bash", str(PUBLISH), "9.9.9", str(files), str(notes_file)],
                       capture_output=True, text=True, env=env, timeout=30)
    log = (tmp_path / "log").read_text() if (tmp_path / "log").exists() else ""
    return r, log, tmp_path / "body"


def test_a_release_with_its_notes_and_every_asset_goes_public_with_those_notes(tmp_path):
    notes = "---\ntitle: Release v9.9.9 notes\ncreated: 2026-12-17\n---\n\n# Release v9.9.9\n\nBody.\n"
    r, log, body = _publish(tmp_path, notes)
    assert r.returncode == 0, r.stdout + r.stderr
    edit = [line for line in log.splitlines() if line.startswith("release edit")]
    assert len(edit) == 1 and "v9.9.9" in edit[0]
    assert "--draft=false" in edit[0] and "--latest" in edit[0]
    assert body.read_text() == "\n# Release v9.9.9\n\nBody.\n"     # frontmatter dropped


def test_without_notes_the_release_stays_a_draft(tmp_path):
    r, log, _ = _publish(tmp_path, None)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "release edit" not in log
    assert "stays a draft" in r.stdout


@pytest.mark.parametrize("on_release", [
    {"SwarmAI_9.9.9_x64.dmg": b"an older build", "latest.json": b"{}"},   # stale asset
    {"latest.json": b"{}"},                                                # missing asset
])
def test_a_draft_that_does_not_hold_exactly_this_runs_files_is_not_published(tmp_path, on_release):
    r, log, _ = _publish(tmp_path, "# notes\n", on_release)
    assert r.returncode != 0
    assert "release edit" not in log
    assert "SwarmAI_9.9.9_x64.dmg" in r.stdout


def test_packages_are_prepared_when_the_version_lands_and_publishing_is_the_tag():
    prepare, publish = _wf(), _wf(PUBLISH_WF)
    assert prepare[True]["push"] == {"branches": ["main"], "paths": ["VERSION"]}
    assert prepare["permissions"] == {"contents": "read"}            # it cannot publish
    assert not any("contents: write" in str(j.get("permissions")) for j in prepare["jobs"].values())
    ready = prepare["jobs"]["ready"]
    assert set(ready["needs"]) == set(prepare["jobs"]) - {"ready"}     # the last job: all of it passed
    assert ready["steps"][-1]["run"] == 'bash .github/scripts/find-prepared-release.sh ready'
    pub = publish["jobs"]["publish"]
    names = [s.get("name") for s in pub["steps"]]
    create, public = (pub["steps"][names.index(n)] for n in ("Create GitHub Release", "Publish the release"))
    assert names.index("Create GitHub Release") < names.index("Publish the release")
    assert create["with"]["draft"] is True and "publish-release.sh" in public["run"]
    fetched = [s["with"] for s in pub["steps"] if "download-artifact" in s.get("uses", "")]
    assert len(fetched) == 2 and all(w["run-id"] == "${{ steps.find.outputs.run }}" for w in fetched)
    # the look at the tag, at what is public and at the runs is in the job that publishes: a
    # rerun of it looks again (a tag can have moved), and nothing goes on without an answer
    look = names.index("Which run's packages")
    assert all(s["if"] == "steps.find.outputs.run != ''" for s in pub["steps"][look + 2:])


def test_only_a_tag_reaches_the_tokens_that_publish():
    """`workflow_run` matches a workflow by its name, and a fork's pull request can bring one
    named Release: its commit would then run with these tokens (review of 2026-12-31)."""
    publish = _wf(PUBLISH_WF)
    assert publish[True] == {"push": {"tags": ["v*"]}, "workflow_dispatch": None}
    jobs = publish["jobs"]
    assert jobs["publish"]["if"] == "github.ref_type == 'tag'"         # a branch named v1.2.3 is none
    assert all(j["needs"] == "publish" for n, j in jobs.items() if n != "publish")
    assert not any("ref" in s.get("with", {}) for j in jobs.values() for s in j["steps"]
                   if "checkout" in s.get("uses", ""))                 # the tagged commit's own scripts


def test_no_other_run_cancels_the_ci_inside_a_release():
    # release runs share the ref main (a night, a newer version, by hand)
    group = _wf(ROOT / ".github" / "workflows" / "ci.yml")["concurrency"]["group"]
    assert group == "ci-${{ github.workflow == 'CI' && github.ref || github.run_id }}"


FIND = ROOT / ".github" / "scripts" / "find-prepared-release.sh"

FAKE_GH_RUNS = r"""#!/usr/bin/env bash
# `release view` answers as $FAKE_RELEASE says; the runs of the commit are $FAKE_RUNS
# ("<id> <status> <conclusion>" lines, newest first), from the second look on $FAKE_THEN when it
# is set; a run's `ready` job has started when $FAKE_READY names the run; a started workflow is
# recorded.
case "$*" in
  "release view "*)
    case "$FAKE_RELEASE" in
      none) echo "release not found" >&2; exit 1 ;;
      down) echo "HTTP 502: Bad Gateway" >&2; exit 1 ;;
      *) echo "$FAKE_RELEASE" ;;
    esac ;;
  "workflow run "*)
    if [ "$FAKE_LOST" = 1 ] && [ ! -e "$FAKE_LOG.lost" ]; then touch "$FAKE_LOG.lost"; echo "HTTP 502" >&2; exit 1; fi
    shift 2; echo "$*" >> "$FAKE_LOG" ;;
  *"/jobs?"*) case "$2" in */runs/"$FAKE_READY"/*) echo ready ;; esac ;;
  *release.yml/runs*)
    if [ -e "$FAKE_LOG.looked" ] && [ "$FAKE_THEN" != - ]; then printf '%s' "$FAKE_THEN"; else printf '%s' "$FAKE_RUNS"; fi
    touch "$FAKE_LOG.looked" ;;
  *) exit 3 ;;
esac
"""


def _find(tmp_path, what: str, *, tags=("v9.9.9",), runs: str = "", then: str = "-", ready: str = "-",
          release: str = "none", tag: str = "v9.9.9", moved: bool = False, lost: bool = False):
    """find-prepared-release.sh in a clone of a repository whose tip is VERSION 9.9.9."""
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    origin, clone = tmp_path / "origin", tmp_path / "clone"
    subprocess.run([*git, "init", "-q", str(origin)], check=True)
    (origin / "VERSION").write_text("9.9.9\n")
    subprocess.run([*git, "-C", str(origin), "add", "."], check=True)
    subprocess.run([*git, "-C", str(origin), "commit", "-qm", "release"], check=True)
    subprocess.run([*git, "clone", "-q", str(origin), str(clone)], check=True)
    if moved:
        subprocess.run([*git, "-C", str(origin), "commit", "-q", "--allow-empty", "-m", "later"], check=True)
    for t in tags:                                       # annotated, as a release's tag is
        subprocess.run([*git, "-C", str(origin), "tag", "-a", t, "-m", "r"], check=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(FAKE_GH_RUNS)
    (bindir / "gh").chmod(0o755)
    out, log = tmp_path / "out", tmp_path / "log"
    out.touch(), log.touch()
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(tmp_path), "GH_REPO": "o/r", "GITHUB_OUTPUT": str(out),
           "FAKE_LOG": str(log), "FAKE_RUNS": runs, "FAKE_THEN": then, "FAKE_READY": ready,
           "FAKE_RELEASE": release, "FAKE_LOST": str(int(lost)), "POLL_S": "0"}
    r = subprocess.run(["bash", str(FIND), *(["ready"] if what == "ready" else ["tag", tag])], cwd=clone,
                       capture_output=True, text=True, env=env, timeout=30)
    return r, dict(line.split("=", 1) for line in out.read_text().splitlines()), log.read_text().splitlines()


@pytest.mark.parametrize("kw, started", [
    ({}, ["release-publish.yml --ref v9.9.9"]),
    ({"lost": True}, ["release-publish.yml --ref v9.9.9"]),                      # one lost call is made again
    ({"tags": ("v9.9.8", "v9.9.9")}, ["release-publish.yml --ref v9.9.9"]),      # the version's own tag
    ({"tags": ()}, []),
    ({"moved": True}, []),                                                       # the tag is on another commit
])
def test_packages_that_pass_after_the_tag_publish_it_and_without_a_tag_nothing(tmp_path, kw, started):
    r, _, ran = _find(tmp_path, "ready", **kw)
    assert r.returncode == 0, r.stderr
    assert ran == started


TAKES_8 = {"run": "8", "version": "9.9.9"}


@pytest.mark.parametrize("kw, want, started", [
    # a newer run of the commit failed (a night): the one that passed is still the release's
    ({"runs": "9 completed failure\n8 completed success\n"}, TAKES_8, []),
    ({"runs": "8 completed success\n", "release": "true"}, TAKES_8, []),         # a draft is not public
    ({"runs": "8 completed success\n", "release": "false"}, {}, []),             # public already
    ({"runs": "8 in_progress null\n"}, {}, []),                                  # its last job will find the tag
    # its last job had started, and may have looked before the tag was there: wait for its end
    ({"runs": "8 in_progress null\n", "ready": "8", "then": "8 completed success\n"}, TAKES_8, []),
    ({}, {}, ["release.yml --ref v9.9.9"]),                                      # nothing was prepared for it
    ({"then": "8 queued null\n"}, {}, []),                                       # its push came just before
    ({"runs": "9 completed failure\n"}, {}, []),                                 # its rerun comes back
])
def test_a_tag_publishes_the_packages_its_commit_has(tmp_path, kw, want, started):
    r, out, ran = _find(tmp_path, "tag", **kw)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (out, ran) == (want, started)


@pytest.mark.parametrize("kw, said", [
    ({"release": "down"}, "cannot tell whether v9.9.9 is public"),      # an error is not "no release"
    ({"moved": True}, "no longer points at"),
])
def test_a_tag_is_not_published_on_a_doubt(tmp_path, kw, said):
    r, out, ran = _find(tmp_path, "tag", runs="8 completed success\n", **kw)
    assert r.returncode == 1 and said in r.stdout
    assert out == {} and ran == []


def test_a_tag_that_is_not_the_commits_version_is_refused(tmp_path):
    r, out, ran = _find(tmp_path, "tag", tag="v9.9.8", tags=("v9.9.8",), runs="8 completed success\n")
    assert r.returncode == 1 and out == {} and ran == []


def test_ci_can_run_inside_the_release_without_cancelling_mains_ci():
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert "workflow_call" in ci[True]
    # a called workflow sees the caller's ref: a manual release from main would otherwise
    # share main's group and cancel, or be cancelled by, main's own CI run
    assert "github.workflow == 'CI'" in ci["concurrency"]["group"]


# ── a job no runner ever picked up is rerun, nothing else ───────────────────────

RERUN = ROOT / ".github" / "scripts" / "rerun-unstarted-jobs.sh"

FAKE_GH_JOBS = r"""#!/usr/bin/env bash
# `api .../jobs --jq ...` prints the "<conclusion>\t<steps>\t<name>" lines of $FAKE_JOBS the
# script's filter selects (failure, cancelled, timed_out; the real filter is checked against
# a real run's jobs); `run rerun` is recorded.
# `api .../runs/<id>` alone answers $FAKE_META, `api ... -F per_page=1` (the newest run of its
# branch and event) 200.
echo "$*" >> "$FAKE_LOG"
case "$*" in
  "api repos/o/r/actions/runs/123 --jq "*) echo "$FAKE_META"; exit 0 ;;
  "api -X GET "*) echo 200; exit 0 ;;
esac
case "$1" in
  api) grep -E '^(failure|cancelled|timed_out)'$'\t' "$FAKE_JOBS" || true ;;
  run) [ "$2" = rerun ] || exit 3 ;;
  *) exit 3 ;;
esac
"""


FAKE_SLEEP = """#!/usr/bin/env bash
echo "sleep $*" >> "$FAKE_LOG"
"""


def _rerun(tmp_path, jobs: list[tuple[str, int, str]], *args: str, meta: str = ":::"):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(FAKE_GH_JOBS)
    (bindir / "gh").chmod(0o755)
    (bindir / "sleep").write_text(FAKE_SLEEP)          # the wait is recorded, never slept
    (bindir / "sleep").chmod(0o755)
    (tmp_path / "jobs").write_text("".join(f"{c}\t{n}\t{name}\n" for c, n, name in jobs))
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "FAKE_LOG": str(tmp_path / "log"),
           "FAKE_JOBS": str(tmp_path / "jobs"), "GH_REPO": "o/r", "FAKE_META": meta}
    r = subprocess.run(["bash", str(RERUN), "123", *args], capture_output=True, text=True, env=env, timeout=30)
    log = (tmp_path / "log").read_text() if (tmp_path / "log").exists() else ""
    return r, [line for line in log.splitlines() if line.startswith(("run rerun", "sleep"))]


def test_a_job_no_runner_picked_up_is_rerun(tmp_path):
    # macOS arm64 runner capacity: the job waits, is cancelled with zero steps, and the
    # release (now published by its own run) would stay a draft until someone reran it
    r, reruns = _rerun(tmp_path, [("success", 9, "build (linux-x64)"),
                                  ("cancelled", 0, "verify (macos-arm64)"),
                                  ("skipped", 0, "publish")])
    assert r.returncode == 0, r.stdout + r.stderr
    assert reruns == ["run rerun 123 --failed"]


@pytest.mark.parametrize("attempt, waits", [("1", []), ("2", ["sleep 300"]), ("5", ["sleep 300"])])
def test_a_rerun_after_the_first_waits_before_it_reruns(tmp_path, attempt, waits):
    # the pool that missed one 15-minute wait often misses the next one queued at once
    r, calls = _rerun(tmp_path, [("cancelled", 0, "backend-macos")], attempt)
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls == [*waits, "run rerun 123 --failed"]


@pytest.mark.parametrize("jobs", [
    [("failure", 7, "build (windows-x64)"), ("cancelled", 0, "verify (macos-arm64)")],  # a real failure too
    [("failure", 7, "build (windows-x64)")],                                            # only a real failure
    [("success", 9, "build (linux-x64)"), ("skipped", 0, "publish")],                   # nothing failed
])
def test_a_run_with_a_failure_that_ran_is_left_for_a_person(tmp_path, jobs):
    r, reruns = _rerun(tmp_path, jobs)
    assert r.returncode == 0, r.stdout + r.stderr
    assert reruns == []


@pytest.mark.parametrize("file, reruns", [("ci.yml", []), ("release.yml", ["run rerun 123 --failed"])])
def test_a_newer_run_supersedes_a_ci_run_and_never_a_release(tmp_path, file, reruns):
    # both are pushes to main; the older release may be the one that is tagged
    r, calls = _rerun(tmp_path, [("cancelled", 0, "build (macos-arm64)")], meta=f"7:main:push:.github/workflows/{file}")
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls == reruns


def test_the_rerun_follows_every_failed_release_run_a_bounded_number_of_times():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "release-rerun.yml").read_text())
    assert wf[True]["workflow_run"] == {"workflows": ["Release", "Release publish", "CI"], "types": ["completed"]}
    assert wf["permissions"] == {"actions": "write", "contents": "read"}
    job = wf["jobs"]["rerun"]
    assert "github.event.workflow_run.conclusion == 'failure'" in job["if"]
    assert "github.event.workflow_run.run_attempt < 6" in job["if"]     # five reruns at most
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert "rerun-unstarted-jobs.sh" in run and "github.event.workflow_run.run_attempt }}" in run
