"""Release targets and their installer gate (design 2026-10-24-swarmai-usable-by-anyone
§3.1, §5.1, §7 r14).

- release.yml builds macOS arm64 / x64, Windows x64 and Linux x64 (AppImage) through the one
  developer build path (build-backend.sh -> npm run build -> tauri-build.sh), runs
  scripts/verify_installer.sh on each installer in its own job, and publishes only when every
  build and every verification succeeded (no `always()`, no partial release).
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
COLLECT = ROOT / ".github" / "scripts" / "collect-installer.sh"
TARGETS = {"macos-arm64", "macos-x64", "windows-x64", "linux-x64"}


def _wf():
    return yaml.safe_load(WF.read_text())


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


def test_every_installer_is_verified_and_publish_needs_all_of_it():
    jobs = _wf()["jobs"]
    verify = jobs["verify"]
    assert {i["name"] for i in verify["strategy"]["matrix"]["include"]} == TARGETS
    assert "scripts/verify_installer.sh" in "\n".join(s.get("run", "") for s in verify["steps"])
    pub = jobs["publish"]
    assert set(pub["needs"]) >= {"build", "verify"}
    # no always()/failure()/cancelled(): a failed target or verification blocks the release;
    # the only condition is the dry run (manual or nightly), which skips publishing
    assert pub.get("if") == "needs.prepare.outputs.publish == 'true'"
    assert not any(f in pub["if"] for f in ("always()", "failure()", "cancelled()"))
    assert "gen-latest-json.sh" in "\n".join(s.get("run", "") for s in pub["steps"])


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


def test_a_dry_run_builds_and_verifies_but_publishes_nothing():
    wf = _wf()
    inputs = wf[True]["workflow_dispatch"]["inputs"]   # yaml reads the `on` key as True
    assert inputs["dry_run"]["type"] == "boolean" and inputs["dry_run"]["default"] is False
    jobs = wf["jobs"]
    for job in ("prepare", "build", "build-hive", "verify"):
        assert "dry_run" not in str(jobs[job].get("if", "")), job
        assert "publish" not in str(jobs[job].get("if", "")), job
    assert jobs["prepare"]["outputs"]["publish"] == "${{ steps.version.outputs.publish }}"
    assert "needs.prepare.outputs.publish == 'true'" in jobs["publish"]["if"]
    assert "needs.prepare.outputs.publish == 'true'" in jobs["agentcore-image"]["if"]


def _version_step(event: str, dry_run: str, ref: str, tmp_path):
    """Run prepare's version step as GitHub would for *event*: its expressions substituted,
    VERSION in the working directory, the outputs read back from GITHUB_OUTPUT."""
    step = next(s for s in _wf()["jobs"]["prepare"]["steps"] if s.get("id") == "version")
    script = (step["run"].replace("${{ github.event_name }}", event)
              .replace("${{ github.event.inputs.version }}", "7.7.7")
              .replace("${{ github.event.inputs.dry_run }}", dry_run))
    assert "${{" not in script
    (tmp_path / "VERSION").write_text("2.9.0\n")
    out = tmp_path / "out"
    out.write_text("")
    subprocess.run(["bash", "-c", script], check=True, cwd=tmp_path, timeout=10,
                   env={"PATH": "/usr/bin:/bin", "GITHUB_OUTPUT": str(out), "GITHUB_REF_NAME": ref})
    return dict(line.split("=", 1) for line in out.read_text().split())


@pytest.mark.parametrize("event, dry_run, ref, version, publish", [
    ("push", "", "v2.8.1", "2.8.1", "true"),                    # a release tag publishes
    ("workflow_dispatch", "false", "main", "7.7.7", "true"),
    ("workflow_dispatch", "true", "main", "7.7.7", "false"),    # a manual dry run does not
    ("schedule", "", "main", "2.9.0", "false"),                 # nor does the nightly run
])
def test_only_a_tag_or_a_manual_non_dry_run_publishes(event, dry_run, ref, version, publish, tmp_path):
    assert _version_step(event, dry_run, ref, tmp_path) == {"version": version, "publish": publish}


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


def test_without_notes_in_the_tagged_commit_the_release_stays_a_draft(tmp_path):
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


def test_the_release_goes_public_only_after_ci_on_the_tagged_commit_in_the_same_run():
    jobs = _wf()["jobs"]
    ci = jobs["ci"]
    assert ci["uses"] == "./.github/workflows/ci.yml"
    assert "if" not in ci          # every run, dry runs included: the nightly run proves the call
    pub = jobs["publish"]
    assert "ci" in pub["needs"]
    names = [s.get("name") for s in pub["steps"]]
    step = pub["steps"][names.index("Publish the release")]
    assert names.index("Create GitHub Release") < names.index("Publish the release")
    assert "publish-release.sh" in step["run"]
    assert 'docs/releases/v${{ needs.prepare.outputs.version }}.md' in step["run"]
    assert step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"


def test_ci_can_run_inside_the_release_without_cancelling_mains_ci():
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert "workflow_call" in ci[True]
    # a called workflow sees the caller's ref: a manual release from main would otherwise
    # share main's group and cancel, or be cancelled by, main's own CI run
    assert "github.workflow" in ci["concurrency"]["group"]


# ── a job no runner ever picked up is rerun, nothing else ───────────────────────

RERUN = ROOT / ".github" / "scripts" / "rerun-unstarted-jobs.sh"

FAKE_GH_JOBS = r"""#!/usr/bin/env bash
# `api .../jobs --jq ...` prints the "<conclusion>\t<steps>\t<name>" lines of $FAKE_JOBS the
# script's filter selects (failure, cancelled, timed_out; the real filter is checked against
# a real run's jobs); `run rerun` is recorded.
echo "$*" >> "$FAKE_LOG"
case "$1" in
  api) grep -E '^(failure|cancelled|timed_out)'$'\t' "$FAKE_JOBS" || true ;;
  run) [ "$2" = rerun ] || exit 3 ;;
  *) exit 3 ;;
esac
"""


FAKE_SLEEP = """#!/usr/bin/env bash
echo "sleep $*" >> "$FAKE_LOG"
"""


def _rerun(tmp_path, jobs: list[tuple[str, int, str]], *args: str):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(FAKE_GH_JOBS)
    (bindir / "gh").chmod(0o755)
    (bindir / "sleep").write_text(FAKE_SLEEP)          # the wait is recorded, never slept
    (bindir / "sleep").chmod(0o755)
    (tmp_path / "jobs").write_text("".join(f"{c}\t{n}\t{name}\n" for c, n, name in jobs))
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "FAKE_LOG": str(tmp_path / "log"),
           "FAKE_JOBS": str(tmp_path / "jobs"), "GH_REPO": "o/r"}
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


def test_the_rerun_follows_every_failed_release_run_a_bounded_number_of_times():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "release-rerun.yml").read_text())
    assert wf[True]["workflow_run"] == {"workflows": ["Release", "CI"], "types": ["completed"]}
    assert wf["permissions"] == {"actions": "write", "contents": "read"}
    job = wf["jobs"]["rerun"]
    assert "github.event.workflow_run.conclusion == 'failure'" in job["if"]
    assert "github.event.workflow_run.run_attempt < 6" in job["if"]     # five reruns at most
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert "rerun-unstarted-jobs.sh" in run and "github.event.workflow_run.run_attempt }}" in run
