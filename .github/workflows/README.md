# GitHub Actions workflows

| Workflow | Runs on | What it does |
|---|---|---|
| `ci.yml` | every push to `main`, pull requests | Backend tests (Linux and Windows), frontend tests, version check, security scan. The release gate requires it green on the tagged commit. |
| `release.yml` | a `v*` tag push; every night; manual | Builds macOS arm64, macOS x64, Windows x64 and Linux x64 through `desktop/scripts/build-backend.sh` and `tauri-build.sh`, installs each on a fresh runner (`scripts/verify_installer.sh`), builds and smoke-tests the Hive package, then publishes a **draft** release. The nightly run and a manual run with `dry_run` build and verify everything but publish nothing. |
| `eval-gate.yml` | changes to the eval machinery | Unit tests of the eval gate itself (never an eval). |
| `media-tools.yml`, `media-tools-build.yml` | weekly; changes to the media tools | Builds the ffmpeg release the app downloads. |

## Releasing

Releases are cut with the `s_swarm-release` skill: version bump, local build, tag push,
then `release.yml` builds the draft (about 35 minutes) and the draft is published once
every asset is present and CI on the tagged commit is green.

Before tagging, look at the last nightly `release.yml` run on `main`: a red nightly run
means a platform's build or install is already broken, and the tag would fail the same way.

## Secrets

| Secret | Used for |
|---|---|
| `TAURI_SIGNING_PRIVATE_KEY` | Signing the updater bundles (`.sig`) |
| `SWARMAI_MACOS_CERT_P12`, `SWARMAI_MACOS_CERT_PASSWORD` | macOS signing identity (environment `macos-release`) |
| `AGENTCORE_PUSH_ROLE_ARN` (and variable `AGENTCORE_IMAGE_REPO`) | Pushing the elastic Hive image; skipped when unset |
