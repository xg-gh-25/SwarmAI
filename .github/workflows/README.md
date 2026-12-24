# GitHub Actions workflows

| Workflow | Runs on | What it does |
|---|---|---|
| `ci.yml` | every push to `main`, pull requests | Backend BVT (Linux and macOS), backend smoke import (Windows), frontend tests, version check, security scan. The release gate requires it green on the tagged commit. |
| `release.yml` | a `v*` tag push; every night; manual | Builds macOS arm64, macOS x64, Windows x64 and Linux x64 through `desktop/scripts/build-backend.sh` and `tauri-build.sh`, installs each on a fresh runner (`scripts/verify_installer.sh`), builds and smoke-tests the Hive package, runs CI on the tagged commit, creates the release and makes it public when its notes are in the tagged commit (`docs/releases/v<version>.md`) and the release holds exactly the files this run built (`.github/scripts/publish-release.sh`); without notes it stays a draft. The nightly run and a manual run with `dry_run` build and verify everything but publish nothing. |
| `release-rerun.yml` | a failed `release.yml` or `ci.yml` run | Reruns the jobs no runner ever picked up (cancelled with zero steps, e.g. macOS arm64 capacity), at most five times per run, from the second rerun on after a five-minute wait; a job that ran and failed is left for a person, and a run a newer run of the same branch superseded is not rerun. |
| `eval-gate.yml` | changes to the eval machinery | Unit tests of the eval gate itself (never an eval). |
| `media-tools.yml`, `media-tools-build.yml` | weekly; changes to the media tools | Builds the ffmpeg release the app downloads. |

## Releasing

Releases are cut with the `s_swarm-release` skill: version bump and release notes
(`docs/releases/v<version>.md`) committed together, local build, tag push. `release.yml`
then builds, verifies, runs CI on that commit and publishes by itself (about 35 minutes);
nothing waits for a session. A tag whose commit has no notes file stays a draft.

Before tagging, look at the last nightly `release.yml` run on `main`: a red nightly run
means a platform's build or install is already broken, and the tag would fail the same way.

## Secrets

| Secret | Used for |
|---|---|
| `TAURI_SIGNING_PRIVATE_KEY` | Signing the updater bundles (`.sig`) |
| `SWARMAI_MACOS_CERT_P12`, `SWARMAI_MACOS_CERT_PASSWORD` | macOS signing identity (environment `macos-release`) |
| `AGENTCORE_PUSH_ROLE_ARN` (and variable `AGENTCORE_IMAGE_REPO`) | Pushing the elastic Hive image; skipped when unset |
