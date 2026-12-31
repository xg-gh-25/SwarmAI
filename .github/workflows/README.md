# GitHub Actions workflows

| Workflow | Runs on | What it does |
|---|---|---|
| `ci.yml` | every push to `main`, pull requests | Backend BVT (Linux and macOS), backend smoke import (Windows), frontend tests, version check, security scan. A release is published only from a run in which it was green. |
| `release.yml` | a commit on `main` that changes `VERSION`; every night; manual | Prepares a release and publishes nothing: builds macOS arm64, macOS x64, Windows x64 and Linux x64 through `desktop/scripts/build-backend.sh` and `tauri-build.sh`, installs each like a new user (`scripts/verify_installer.sh`; macOS arm64 in its build job, the others on a fresh runner), builds and smoke-tests the Hive package, runs CI on the commit. It asks for one macOS arm64 runner. |
| `release-publish.yml` | a `v*` tag push; the last job of `release.yml`, on the commit's tag | Publishes the packages the tag's commit already has (`.github/scripts/find-prepared-release.sh`): the later of tag and packages starts it, and a tag without packages starts `release.yml` first. The release goes public when it holds exactly those files and its notes are on `main` (`docs/releases/v<version>.md`, `.github/scripts/publish-release.sh`); without notes it stays a draft. It runs on a tag only, never on another workflow's completion. |
| `release-rerun.yml` | a failed `release.yml`, `release-publish.yml` or `ci.yml` run | Reruns the jobs no runner ever picked up (cancelled with zero steps, e.g. macOS arm64 capacity), at most five times per run, from the second rerun on after a five-minute wait; a job that ran and failed is left for a person, and a CI run a newer one of the same branch superseded is not rerun. |
| `eval-gate.yml` | changes to the eval machinery | Unit tests of the eval gate itself (never an eval). |
| `media-tools.yml`, `media-tools-build.yml` | weekly; changes to the media tools | Builds the ffmpeg release the app downloads. |

## Releasing

Releases are cut with the `s_swarm-release` skill:

1. The commit that bumps `VERSION` (with its changelog section and `docs/releases/v<version>.md`)
   lands on `main`: `release.yml` prepares the packages, about 35 minutes, while the local build
   is checked.
2. Push the tag `v<version>` on that commit. It is the decision to publish: `release-publish.yml`
   makes those packages public in minutes, or as soon as they pass. Nothing waits for a session.

To release a later commit than the one that bumped `VERSION`, tag that one: it is prepared
first (or start `release.yml` by hand before the tag). A red `release.yml` run, nightly or not,
means a platform's build or install is broken: fix it before the next release.

## Secrets

| Secret | Used for |
|---|---|
| `TAURI_SIGNING_PRIVATE_KEY` | Signing the updater bundles (`.sig`) |
| `SWARMAI_MACOS_CERT_P12`, `SWARMAI_MACOS_CERT_PASSWORD` | macOS signing identity (environment `macos-release`) |
| `AGENTCORE_PUSH_ROLE_ARN` (and variable `AGENTCORE_IMAGE_REPO`) | Pushing the elastic Hive image; skipped when unset |
