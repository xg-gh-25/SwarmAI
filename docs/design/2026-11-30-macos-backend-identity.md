---
title: The macOS backend keeps its privacy grants — one signing identity, one fixed runtime path
date: 2026-11-30
created: 2026-11-30
updated: 2026-11-30
status: draft r2 (r1, the SwarmAI.app bundle, dropped after review)
project: SwarmAI
---

# The macOS backend keeps its privacy grants: one signing identity, one fixed runtime path

## 1. The problem, from the user's side

Measured on the owner's Mac, 2026-11-30 (`log show`, subsystem `com.apple.TCC`):

- Every new backend build is a **new program** to macOS. The TCC subject was
  `identifier=python-backend-5555494476…, binary_path=~/.swarm-ai/runtime/2.6.0/python-backend`.
  The designated requirement was the build's `cdhash`, and the identifier carried a hash too, so
  six builds that afternoon were six programs. Each was asked for the Desktop folder again
  (`Failed to match existing code requirement` at the same path).
- Until the person answers, every git call into a checkout under `~/Desktop` waits and times out
  (the worktree sweep's "git could not tell — kept" after each daemon start; `c35a3aceb` made it a
  keep, the cause is this).
- Everything an agent runs (Claude CLI, bash, git) is a child of the backend, so each permission an
  agent touches is asked for, and listed in System Settings, as "python-backend", once per build.

| User | Today | After this change |
|---|---|---|
| Installs the release, keeps a project under Desktop/Documents | asked again after every update | asked once; updates keep the grant |
| Builds from source on a Mac | asked again after every build | asked once per machine (local identity) |
| Windows, Linux, Hive | no TCC | unchanged |

## 2. How macOS keys a grant

A bare executable's grant is kept under its **path** and checked against its **designated
requirement** (§1: the same path failed only the requirement). So two things must hold across
builds and updates: the requirement, and the path.

- **Requirement**: signed with one certificate and the fixed identifier `com.swarmai.backend`, it
  becomes `identifier "com.swarmai.backend" and certificate leaf = H"…"` (measured on a re-signed
  copy). `e824294d5` does this for local builds.
- **Path**: today it is `runtime/<version>/python-backend`, new with every release. It becomes one
  fixed path.

## 3. Decisions

**D1. One fixed runtime path.** `runtime_deploy` still stages and checks each version in
`runtime/<version>/`; `switch_current` then moves it into `runtime/active/` (the running copy to
`runtime/previous/`), the same rename-swap `scripts/daemon-lib.sh` already uses. The daemon always
runs `runtime/active/python-backend`. A symlink does not work: TCC sees the real path. `current`
keeps naming the version that is in `active/`; rollback swaps `previous/` back.

**D2. One release certificate, in CI.** A self-signed code-signing certificate made once
("SwarmAI Release", ten-year validity: a new leaf asks every user again). The macOS release job
imports it into a temporary keychain right before the signing step (not at job start: `npm ci`,
`uv sync` and build scripts run third-party code), non-extractable, with the partition list set for
headless codesign, sets `SWARMAI_SIGNING_IDENTITY` (which `desktop/scripts/macos-signing.sh` already reads for the backend and, through `tauri-build.sh`, the app), and deletes the keychain in an `always()` step. The secrets sit in a GitHub
Environment limited to release tags. Without the secret (forks, PRs) the build is ad-hoc, as today.

**D3. Source builds sign with the machine's local identity** (`e824294d5`; made once by `scripts/create-macos-signing-identity.sh`), including the onedir
`binaries/python-backend-<target>` tree that `daemon-lib.sh` and `dev.sh` (and, until it was deleted as
unreachable, `install_backend_daemon.py`) deploy, not only the staged installer copy.

**Not done: the SwarmAI.app bundle (r1).** It would show a proper name in Settings, but the
review found it moves the executable away from the files the backend finds next to itself
(`utils/bundle_paths.py:52-63`, `utils/runtime_paths.py:51`: seed DB, default agent, MCP resources),
adds symlinks the manifest does not check, collides one bundle id across release and source builds,
meets macOS App Management protection on prune, can be double-clicked into a second backend, and
makes a grant portable: any copy of any old release bundle anywhere would inherit it.

## 4. The name in Settings

With D1 the name stays "python-backend", but one row instead of one per build. Renaming the
executable (e.g. `swarmai-agent`) would show that name; it touches every place that keys on the
basename (`pipeline_command.py`, `run_owner_gate.py`, `security_hooks.py`, `turnView.ts`, the
launcher, `runtime_deploy`, the build and verify scripts) and must not be `swarmai`
(`caller_claim.py` treats that name as the app). Separate change, if wanted.

**Done (2026-12-01):** the executable is `SwarmAI-Agent` (`SwarmAI-Agent.exe` on Windows), the
signing identifier stays `com.swarmai.backend`, the directories keep their names
(`python-backend/` resource dir, `binaries/python-backend-<target>`, `runtime/active/`). Every
reader accepts `python-backend` too (an install not yet updated, a `previous/` a rollback swaps
back, the legacy `daemon/`), through one lookup per language: `runtime_deploy::backend_exe_in`,
`utils.backend_bin.backend_exe_in` / `is_backend_program`, `_swarm_backend_exe` in the shell
scripts. Settings then lists `SwarmAI-Agent`.

## 5. What changes

| Where | Change |
|---|---|
| `desktop/src-tauri/src/runtime_deploy.rs` | `switch_current` / `rollback` rename-swap into `active/` and `previous/`; `current_exe` returns `active/<exe>`; the prune keeps both; unit tests for deploy → switch → rollback, and for an install that still has only `runtime/<version>/` (first start after the update moves it into `active/`) |
| `desktop/src-tauri/src/lib.rs` | the deploy at start (`:1959-1990`): copy the new wrapper before switching, so a restart in between never runs an old wrapper against the new layout |
| `desktop/resources/daemon/swarmai_backend.sh` | runs `runtime/active/python-backend`; falls back to `runtime/<current>/` and then the legacy `~/.swarm-ai/daemon/` |
| `backend/utils/runtime_paths.py` | `current_backend_dir()` reads `active/` first |
| `desktop/scripts/build-backend.sh` | sign both copies (D3) |
| `.github/workflows/release.yml` | D2 |
| `scripts/verify_installer.sh` | C6: the requirement is not a bare cdhash when an identity was set; C8/C14/C15 read `runtime/active/` |
| `screen_capture.rs:9-15` comment | the attribution text names the fixed path |
| tests | `test_macos_signing_identity.py`, `test_installer_bundles_backend.py`, `test_runtime_paths.py`, `test_daemon_deploy_resources.py`, the `runtime_deploy` Rust tests |

## 6. What we give up

- Existing macOS users are asked once more per grant after this update (new requirement, new path).
- The release key sits in GitHub secrets and a self-signed leaf cannot be revoked: a leaked key
  lets someone sign a program that macOS accepts at `runtime/active/python-backend`. Writing there
  already needs the user's own account (threat tier 3 in the trust-boundary design).
- Settings keeps the name "python-backend" (§4).

## 7. Verification

| # | Question | How | Must hold |
|---|---|---|---|
| V1 | Does a signed backend at one fixed path keep its grant across builds, run the real way? | install build 1 into `runtime/active/`, start through launchd (bash wrapper → caffeinate → backend), have a child `git` read a checkout under `~/Desktop`; repeat with build 2 | asked at build 1 only |
| V2 | Is a self-signed release worse than ad-hoc for Gatekeeper? | quarantine a copy of each (`xattr -w com.apple.quarantine`), `spctl -a -t exec -vv`, open from Finder | same verdict, same "Open Anyway" path |
| V3 | Upgrade and rollback | `runtime_deploy` tests above; one real update from today's layout on this Mac | the daemon starts in every direction |
| V4 | Installer checks | `scripts/verify_installer.sh` on a built app | C3, C6, C8, C13–C15 pass |

V1 is the owner's build and restart twice; it needs one Desktop dialog click.

## 8. Execution plan

| Part | Runs where | Waits for |
|---|---|---|
| D1 + D3 code and V3/V4 tests | this Mac (codesign, launchd; a Linux Hive cannot run them) | nothing |
| V2 | this Mac | nothing |
| D2: certificate made, secrets set | the owner's OK (secrets leave the machine) | V2 |
| release.yml | this Mac | D2 |
| V1 | owner's build + restart ×2 | D1, D3 landed |

Separate: what touched Photos and Media Library at 15:44 and 16:19.
