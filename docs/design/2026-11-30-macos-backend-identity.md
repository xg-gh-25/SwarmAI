---
title: The macOS backend gets one identity — SwarmAI.app bundle and one release certificate
date: 2026-11-30
created: 2026-11-30
updated: 2026-11-30
status: draft r1
project: SwarmAI
---

# The macOS backend gets one identity: an app bundle named SwarmAI, signed by one certificate

## 1. The problem, from the user's side

Measured on the owner's Mac, 2026-11-30 (`log show`, subsystem `com.apple.TCC`):

- Every new backend build is a **new program** to macOS. The TCC subject was
  `identifier=python-backend-5555494476…, binary_path=~/.swarm-ai/runtime/2.6.0/python-backend`; the
  identifier carries a hash and changed six times that afternoon, once per build. The designated
  requirement was `cdhash H"…"`, which changes with every build. Each one asked for the
  Desktop folder again (`Failed to match existing code requirement`).
- Until the person answers, every git call into a checkout under `~/Desktop` waits and times out.
  That is the "git could not tell — kept" the worktree sweep logged after each daemon start (fixed to
  a keep in `c35a3aceb`); the cause is still there.
- System Settings → Privacy lists the grants under **"python-backend"**, one entry per build, a name
  no user recognises. Everything an agent runs (Claude CLI, bash, git) is a child of the backend, so
  every permission an agent touches is asked for in that name: the same afternoon it asked for
  Photos, Media Library, Network Volumes and App Data.

Who meets it:

| User | Today | After this change |
|---|---|---|
| Installs the release, keeps a project under Desktop/Documents | asked again after every update, under "python-backend" | asked once, under "SwarmAI"; updates keep the grant |
| Builds from source on a Mac | asked after every build | asked once per machine (local identity, `scripts/create-macos-signing-identity.sh`) |
| Windows, Linux, Hive | no TCC | unchanged |

## 2. Why signing alone is not enough

`e824294d5` (not landed) signs the backend with a fixed identifier and the local certificate, so the
requirement becomes `identifier "com.swarmai.backend" and certificate leaf = H"…"`. That holds across
builds **at the same path**. But macOS keeps a grant for a bare executable under its path
(to verify: §6 V1), and the runtime path changes with every release (`runtime/<version>/`). So a
release user would still be asked after every update. A program inside an app bundle is kept under
its bundle identifier instead, and its bundle name is what Settings shows.

## 3. Decisions

**D1. On macOS the backend is an app bundle: `SwarmAI.app`, bundle identifier
`com.swarmai.backend`.** Built by PyInstaller's own `BUNDLE()` step (6.18 here), which lays out a
onedir build as a signable bundle (code in `Contents/MacOS` and `Contents/Frameworks`, data in
`Contents/Resources`). The executable inside keeps its name `python-backend`, so every check that
matches the name (`security_hooks`, `run_owner_gate`, `pipeline_command`) and every caller that uses
`sys.executable` / `$SWARM_BACKEND_BIN` keeps working. No space in the path, so unquoted shell uses
do not break. Windows and Linux keep today's onedir layout.

- Display name: `SwarmAI` (the main app rarely needs a privacy grant itself; the backend is what
  asks). Alternative: `SwarmAI Agent`, if two "SwarmAI" rows ever appear side by side.

**D2. One release certificate, kept in CI.** A self-signed code-signing certificate made once
("SwarmAI Release"), its PKCS#12 and password in two GitHub secrets. The macOS release job imports
it into a temporary keychain and sets `SWARMAI_SIGNING_IDENTITY`; `desktop/scripts/macos-signing.sh`
(from `e824294d5`) already reads that variable and signs the backend bundle and the app with it. A
fork or a PR build without the secret signs ad-hoc, as today. A source build on a Mac uses the
machine's local identity.

- No Apple Developer account: Gatekeeper still says the developer is unidentified, as it does for
  today's ad-hoc build (to verify: §6 V2). A Developer ID later replaces the certificate; users are
  asked once more at that switch.

**D3. Old layout stays readable.** A runtime version dir from before this change has
`python-backend` at its top; rollback (`previous`) can point at one. The launcher
(`swarmai_backend.sh`) and `runtime_deploy::current_exe` look for
`<version>/SwarmAI.app/Contents/MacOS/python-backend` first, then `<version>/python-backend`.

## 4. What changes

| Where | Change |
|---|---|
| `desktop/scripts/build-backend.sh` | macOS: spec adds `BUNDLE(name='SwarmAI.app', bundle_identifier='com.swarmai.backend', info_plist={CFBundleName, CFBundleDisplayName, CFBundleShortVersionString, LSUIElement})`; sign the bundle (`codesign --force --deep --sign "$ID"`); stage `bundle-backend/python-backend/SwarmAI.app`. Replaces the single-file sign of `e824294d5` |
| `desktop/scripts/write_install_manifest.py`, `runtime_deploy.rs` | manifest and deploy carry the bundle tree; `exe_path(version_dir)` resolves the macOS bundle executable, then the old top-level one (D3); `current_exe`, `deploy` and `lib.rs`'s bundled-backend check go through it |
| `desktop/resources/daemon/swarmai_backend.sh` | `DAEMON_BINARY` from the same two-step lookup |
| `.github/workflows/release.yml` | macOS jobs: import the release certificate into a temporary keychain when the secret is set, export `SWARMAI_SIGNING_IDENTITY`, delete the keychain after |
| `prod.sh`, `scripts/daemon-lib.sh`, `scripts/verify_installer.sh` | the bundled-backend checks find the executable through the bundle; C6 also checks the designated requirement is not a bare cdhash when an identity was set |
| tests | `test_installer_bundles_backend.py`, the `runtime_deploy` unit tests (both layouts), `test_macos_signing_identity.py` |

Nothing changes for Python code inside the backend, the Hive image, Windows or Linux.

## 5. What we give up

- Every existing macOS user is asked once more for each grant, under the new name; the old
  "python-backend" rows stay in Settings until removed by hand.
- The release certificate's private key lives in GitHub secrets. Whoever has it can sign a program
  that macOS treats as SwarmAI's backend for the grants users gave it. Same exposure as any signing
  key; a Developer ID would be held the same way.
- The installer grows by nothing; the bundle is the same files rearranged.

## 6. Verification (decided now)

| # | Question | How | Must hold |
|---|---|---|---|
| V1 | Does macOS keep a bare executable's grant by path, and a bundled one's by bundle id, and show the bundle name? | a two-line C program that lists `~/Desktop`, signed with the local identity: run it bare from two paths, then inside `SwarmAI.app` from two paths | bare: asked again at the second path; bundled: asked once, the dialog and Settings say "SwarmAI" |
| V2 | Is a self-signed release worse than ad-hoc for Gatekeeper? | quarantine (`xattr -w com.apple.quarantine`) a copy of each, `spctl -a -t exec -vv`, open from Finder | same verdict and same "Open Anyway" path for both |
| V3 | Does the bundled backend run and pass the installer checks? | `build-backend.sh`, `tauri-build.sh`, `scripts/verify_installer.sh` on the built app | C3 manifest, C6, C13 pass; `codesign --verify --deep --strict` on both bundles |
| V4 | Upgrade and rollback across layouts | `runtime_deploy` tests: deploy a bundle build over an old-layout version, roll back to it | the daemon starts in both directions |
| V5 | The grant survives a rebuild | the owner builds and restarts twice | the second start asks for nothing |

V1 and V2 come first: if V1 shows that a signed bare executable keeps its grant across paths, D1 is
not needed and only the name problem is left to weigh.

## 7. Execution plan

| Part | Runs where | Waits for |
|---|---|---|
| V1 + V2 prototypes | this Mac (needs one Desktop dialog click) | nothing |
| D1 + D3 code, tests V3 V4 | this Mac (codesign, TCC; a Linux Hive cannot run them) | V1 |
| D2: release certificate made, two secrets set | the owner's OK (secrets leave the machine) | V2 |
| release.yml change | this Mac | D2 |
| V5 | the owner's build + restart | D1, D3 landed |

Separate, not in this change: find what touched Photos and Media Library at 15:44 and 16:19.
