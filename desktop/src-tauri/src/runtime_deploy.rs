//! Versioned backend runtime: deploy the installer's bundled backend under
//! `<runtime root>/` and make it the one the daemon starts (design
//! docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.1; the fixed path on macOS:
//! docs/design/2026-11-30-macos-backend-identity.md D1).
//!
//! The daemon never runs the copy inside the app bundle (an update replaces those
//! files while the process runs). Every version is staged and checked in its own
//! `<version>/` dir; where it then runs from depends on the layout the caller picks:
//!
//! ```text
//! <root>/                     macOS/Linux ~/.swarm-ai/runtime, Windows %LOCALAPPDATA%\SwarmAI\runtime
//!   <version>/                SwarmAI-Agent[.exe], _internal/, resources/, .version, .deployed
//!   current                   text file: the version the daemon starts
//!   failed                    text file: the marker of the last build rolled back from
//! macOS (`FIXED_PATH`, `switch_current`): the daemon always runs one path
//!   active/                   the running version, renamed in from <version>/
//!   previous/                 the one rollback copy; previous/.slot names its version
//! Windows, Linux (`switch_pointer`): the daemon runs <version>/ itself
//!   previous                  text file: the one rollback version
//! ```
//!
//! Why one path on macOS: macOS keeps a bare executable's privacy grant (Desktop,
//! Documents, ...) under its path plus its designated requirement. A path with the
//! version in it is new on every release, so every update asked the user again. The
//! slots are renamed, never symlinked: TCC sees the real path. Windows and Linux have
//! no TCC, and Windows cannot rename a directory that holds a running executable or a
//! loaded DLL, so they keep the version dir; the slot functions themselves do not
//! depend on the platform and are tested on every one.
//!
//! - `install` is what the app calls: `migrate_to_active` (slots only), `deploy`, then
//!   `switch_current` or `switch_pointer`; it returns the executable the daemon starts.
//! - `deploy` copies `<resource_dir>/python-backend` (and the resource files the backend
//!   reads, into `resources/`) into a staging dir, checks every backend file against the
//!   installer's `install-manifest.json` (sha256), then renames it into `<version>/`. A
//!   copy whose `.deployed` marker names the same manifest (in `<version>/`, `active/` or
//!   `previous/`) is reused as is.
//! - `switch_current` renames the running copy from `active/` to `previous/` (the old
//!   `previous/` is dropped) and the new version into `active/`, writes `current`, and
//!   removes every other dir that does not start with a dot (other versions, and dev
//!   tooling's `active.prev` rollback copy). A copy that is broken, or the same version rebuilt
//!   without a manifest, is replaced instead, so it never displaces the real `previous/`.
//!   A same-version rebuild keeps the running copy under the name `<version>.app-prev`.
//! - `switch_pointer` writes `current` atomically (tmp + rename), moves the old value to
//!   the `previous` file, and prunes every other version dir.
//! - `migrate_to_active` moves an install from before the slots (only `<version>/` dirs
//!   and the `current` / `previous` files) into `active/` and `previous/`. Only where no
//!   daemon runs from those dirs: the backend re-opens its own files by path.
//! - `rollback` swaps `previous/` back into `active/` (the version layout: points
//!   `current` at `previous`) and records the build it left in `failed`, which is then
//!   not deployed again by itself (`bundle_failed_before`). `drop_current` hands the
//!   daemon back to the legacy `~/.swarm-ai/daemon/`.
//! - `bundle_needs_deploy` is the cold-start decision, `upgrade_decision` the one made
//!   while a daemon answers; `bundled_build_differs` is their same-version half. Neither
//!   ever replaces a backend newer than the app (`newer_installed`, by
//!   `compare_versions`): an app older than the installed daemon (the daemon was built
//!   from source, or an old installer was opened) keeps it and says so. `install` refuses
//!   such a version too, so no caller downgrades by mistake, and the app's launch files
//!   (the macOS launchd wrapper, plist and guardian) stay those of the newer backend
//!   (`bundle_owns_launch_files`, `keeps_installed_launch_file`). Going back to an older version on purpose is
//!   `rollback`, which does not go through `install`, or deploying that version's backend
//!   with the dev tooling (`prod.sh build` from its checkout). Opening an older app alone
//!   no longer does it: that cannot be told apart from the silent downgrade this prevents.
//!
//! Pointer files, not symlinks: the same on Windows (no symlink privilege needed) and
//! readable from the launchd wrapper with one `cat`.
//!
//! The executable is `SwarmAI-Agent` (`exe_name`): macOS lists a bare executable's privacy
//! grants under its file name. Builds before it named it `python-backend`
//! (`legacy_exe_name`), and such a copy can still be in any dir here (an install not yet
//! updated, the `previous/` a rollback swaps back): every reader goes through
//! `backend_exe_in` / `has_backend`, which accept both. New copies carry only the new name.
//!
//! Public: `FIXED_PATH`, `runtime_root`, `exe_name`, `legacy_exe_name`, `backend_exe_in`,
//! `install`, `deploy`, `switch_current`,
//! `switch_pointer`, `migrate_to_active`, `rollback`, `drop_current`, `current_version`,
//! `current_exe`, `bundled_build_differs`, `bundle_needs_deploy`, `bundle_failed_before`,
//! `clear_failed`, `compare_versions`, `newer_installed`, `upgrade_decision`, `Upgrade`,
//! `bundle_owns_launch_files`, `keeps_installed_launch_file`, `RuntimeError`.

use sha2::{Digest, Sha256};
use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

/// Whether this platform runs the backend from the fixed `active/` slot (see the module
/// docs). The one place the layout is chosen; `install` takes it as an argument so both
/// layouts are tested everywhere.
pub const FIXED_PATH: bool = cfg!(target_os = "macos");

const ACTIVE: &str = "active";
const PREVIOUS: &str = "previous";
/// The file inside a slot dir that names the version it holds.
const SLOT: &str = ".slot";
/// Names in the runtime root that are not versions.
const RESERVED: [&str; 4] = [ACTIVE, PREVIOUS, "current", "failed"];

#[derive(Debug)]
pub struct RuntimeError(pub String);

impl std::fmt::Display for RuntimeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl From<std::io::Error> for RuntimeError {
    fn from(e: std::io::Error) -> Self {
        RuntimeError(e.to_string())
    }
}

type Result<T> = std::result::Result<T, RuntimeError>;

/// The backend executable's file name. Never `swarmai` in any case: the person-key claim
/// (`backend/core/caller_claim.py`) treats that name as the app.
pub fn exe_name() -> &'static str {
    if cfg!(windows) { "SwarmAI-Agent.exe" } else { "SwarmAI-Agent" }
}

/// The name builds before the rename gave the executable; only ever read.
pub fn legacy_exe_name() -> &'static str {
    if cfg!(windows) { "python-backend.exe" } else { "python-backend" }
}

/// The backend executable in `dir`: `exe_name()`, else `legacy_exe_name()`, else None.
pub fn backend_exe_in(dir: &Path) -> Option<PathBuf> {
    [exe_name(), legacy_exe_name()].iter().map(|n| dir.join(n)).find(|p| p.is_file())
}

fn has_backend(dir: &Path) -> bool {
    backend_exe_in(dir).is_some()
}

/// The runtime root for this user (see the module docs).
pub fn runtime_root() -> Result<PathBuf> {
    if cfg!(windows) {
        let base = std::env::var("LOCALAPPDATA").ok().filter(|s| !s.is_empty())
            .map(PathBuf::from)
            .or_else(|| std::env::var("USERPROFILE").ok().filter(|s| !s.is_empty())
                .map(|h| PathBuf::from(h).join("AppData").join("Local")))
            .ok_or_else(|| RuntimeError("LOCALAPPDATA and USERPROFILE not set".into()))?;
        Ok(base.join("SwarmAI").join("runtime"))
    } else {
        let home = std::env::var("HOME").ok().filter(|s| !s.is_empty())
            .ok_or_else(|| RuntimeError("HOME not set".into()))?;
        Ok(PathBuf::from(home).join(".swarm-ai").join("runtime"))
    }
}

fn valid_version(v: &str) -> bool {
    !v.is_empty() && v.len() <= 64 && !v.starts_with('.') && !RESERVED.contains(&v)
        && v.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '+' | '_'))
}

fn sha256_file(p: &Path) -> Result<String> {
    let mut f = fs::File::open(p)?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(format!("{:x}", h.finalize()))
}

fn copy_tree(src: &Path, dst: &Path) -> Result<()> {
    fs::create_dir_all(dst)?;
    for entry in fs::read_dir(src)? {
        let entry = entry?;
        let ty = entry.file_type()?;
        let to = dst.join(entry.file_name());
        if ty.is_dir() {
            copy_tree(&entry.path(), &to)?;
        } else if ty.is_symlink() {
            #[cfg(unix)]
            std::os::unix::fs::symlink(fs::read_link(entry.path())?, &to)?;
            #[cfg(not(unix))]
            fs::copy(entry.path(), &to).map(|_| ())?;
        } else {
            fs::copy(entry.path(), &to)?;
        }
    }
    Ok(())
}

fn write_atomic(path: &Path, text: &str) -> Result<()> {
    let tmp = path.with_extension("tmp");
    {
        let mut f = fs::File::create(&tmp)?;
        f.write_all(text.as_bytes())?;
        f.sync_all()?;
    }
    fs::rename(&tmp, path)?;
    Ok(())
}

fn read_pointer(path: &Path) -> Option<String> {
    let v = fs::read_to_string(path).ok()?.trim().to_string();
    valid_version(&v).then_some(v)
}

/// Remove a file, a symlink or a dir tree; a missing path is not an error.
fn remove_path(p: &Path) -> Result<()> {
    match fs::symlink_metadata(p) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.into()),
        Ok(m) if m.is_dir() => Ok(fs::remove_dir_all(p)?),
        Ok(_) => Ok(fs::remove_file(p)?),
    }
}

/// `(manifest sha256, [(path under the python-backend/ resource dir, sha256)])`, or None for a build
/// without a manifest (a local dev build): then only the executable is required.
fn manifest(resource_dir: &Path) -> Result<Option<(String, Vec<(String, String)>)>> {
    let path = resource_dir.join("install-manifest.json");
    if !path.is_file() {
        return Ok(None);
    }
    let digest = sha256_file(&path)?;
    let raw: serde_json::Value = serde_json::from_str(&fs::read_to_string(&path)?)
        .map_err(|e| RuntimeError(format!("install-manifest.json unreadable: {}", e)))?;
    let mut files = Vec::new();
    for f in raw.get("files").and_then(|v| v.as_array()).into_iter().flatten() {
        let (Some(p), Some(s)) = (f.get("path").and_then(|v| v.as_str()),
                                   f.get("sha256").and_then(|v| v.as_str())) else { continue };
        if let Some(rel) = p.strip_prefix("python-backend/") {
            if rel.split('/').any(|c| c == ".." || c.is_empty()) {
                return Err(RuntimeError(format!("install-manifest.json: bad path {}", p)));
            }
            files.push((rel.to_string(), s.to_string()));
        }
    }
    Ok(Some((digest, files)))
}

/// The version in `previous/` (its `.slot`), or the `previous` pointer file of the
/// version layout.
fn previous_version(root: &Path) -> Option<String> {
    let p = root.join(PREVIOUS);
    if p.is_dir() { read_pointer(&p.join(SLOT)) } else { read_pointer(&p) }
}

/// The dir that holds `version`: `active/` or `previous/` when a slot holds it, else
/// `<version>/`.
fn version_dir(root: &Path, version: &str) -> PathBuf {
    let active = root.join(ACTIVE);
    if has_backend(&active) && current_version(root).as_deref() == Some(version) {
        return active;
    }
    let prev = root.join(PREVIOUS);
    if has_backend(&prev) && previous_version(root).as_deref() == Some(version) {
        return prev;
    }
    root.join(version)
}

/// Deploy `version`, then make it the one the daemon starts; returns its executable.
/// `fixed` (the caller passes `FIXED_PATH`): an install from before the slots is
/// moved into them first, and the version is renamed into `active/`. Call it only when
/// no daemon runs from the runtime: the backend re-opens its own files by path.
/// Refused when the runtime already runs a newer version (`newer_installed`): an older
/// app never replaces it, whichever path asks; `rollback` is the deliberate way back.
pub fn install(resource_dir: &Path, root: &Path, version: &str, fixed: bool) -> Result<PathBuf> {
    if let Some(newer) = newer_installed(root, version, None) {
        return Err(RuntimeError(format!(
            "the installed backend {} is newer than this app's {}: not replacing it", newer, version)));
    }
    if fixed {
        migrate_to_active(root)?;
    }
    deploy(resource_dir, root, version)?;
    if fixed {
        switch_current(root, version)?;
    } else {
        switch_pointer(root, version)?;
    }
    current_exe(root)
        .ok_or_else(|| RuntimeError(format!("{} has no executable after the switch", version)))
}

/// Deploy the bundled backend for `version` under `root`; returns the dir it is in.
pub fn deploy(resource_dir: &Path, root: &Path, version: &str) -> Result<PathBuf> {
    if !valid_version(version) {
        return Err(RuntimeError(format!("invalid version {:?}", version)));
    }
    let src = resource_dir.join("python-backend");
    if !has_backend(&src) {
        return Err(RuntimeError(format!("the installer has no backend: {} missing",
                                        src.join(exe_name()).display())));
    }
    let man = manifest(resource_dir)?;
    let marker = match &man {
        Some((digest, _)) => format!("manifest {}", digest),
        None => "no-manifest".to_string(),
    };
    let existing = version_dir(root, version);
    if man.is_some() && has_backend(&existing)
        && fs::read_to_string(existing.join(".deployed")).map(|m| m.trim() == marker).unwrap_or(false)
    {
        return Ok(existing);      // this exact build is already deployed
    }
    let dest = root.join(version);
    fs::create_dir_all(root)?;
    let staging = root.join(format!(".staging-{}", version));
    if staging.exists() {
        fs::remove_dir_all(&staging)?;
    }
    copy_tree(&src, &staging)?;
    // the resource files the backend reads next to its executable (bundle_paths)
    let res = staging.join("resources");
    fs::create_dir_all(&res)?;
    for entry in fs::read_dir(resource_dir)? {
        let entry = entry?;
        let name = entry.file_name();
        let n = name.to_string_lossy();
        // on Windows the resource dir is the install dir: skip the app's own exe / dlls
        let lower = n.to_ascii_lowercase();
        if entry.file_type()?.is_file() && !n.starts_with('.') && !lower.ends_with(".icns")
            && !lower.ends_with(".exe") && !lower.ends_with(".dll")
            && n != "install-manifest.json"
        {
            fs::copy(entry.path(), res.join(&name))?;
        }
    }
    if let Some((_, files)) = &man {
        for (rel, want) in files {
            let got = sha256_file(&staging.join(rel))
                .map_err(|e| RuntimeError(format!("{}: {}", rel, e)))?;
            if &got != want {
                let _ = fs::remove_dir_all(&staging);
                return Err(RuntimeError(format!("{} does not match the install manifest", rel)));
            }
        }
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if let Some(exe) = backend_exe_in(&staging) {
            fs::set_permissions(exe, fs::Permissions::from_mode(0o755))?;
        }
    }
    fs::write(staging.join(".version"), format!("{} release", version))?;
    fs::write(staging.join(".deployed"), &marker)?;
    // The version layout runs <version>/ itself: a new build of the version that runs
    // now keeps the running copy as the rollback version `<version>.app-prev` (its own
    // name: dev tooling owns `<version>.prev`). Only for a manifest build over a working
    // copy: a broken dir or a dev build is replaced as before, so it never displaces the
    // real `previous`. With the slots the running copy is in active/ and
    // `switch_current` keeps it.
    let keep = (!root.join(ACTIVE).is_dir() && man.is_some() && has_backend(&dest)
                && current_version(root).as_deref() == Some(version))
        .then(|| format!("{}.app-prev", version));
    if let Some(k) = &keep {
        let _ = fs::remove_dir_all(root.join(k));
        fs::rename(&dest, root.join(k))?;
    } else if dest.exists() {
        fs::remove_dir_all(&dest)?;
    }
    if let Err(e) = fs::rename(&staging, &dest) {
        if let Some(k) = &keep {
            let _ = fs::rename(root.join(k), &dest);    // `current` must keep a copy
        }
        return Err(e.into());
    }
    if let Some(k) = &keep {
        write_atomic(&root.join(PREVIOUS), k)?;
    }
    Ok(dest)
}

fn marker_of(root: &Path, version: &str) -> Option<String> {
    fs::read_to_string(version_dir(root, version).join(".deployed")).ok()
        .map(|m| m.trim().to_string())
}

fn bundle_marker(resource_dir: &Path) -> Option<String> {
    match manifest(resource_dir) {
        Ok(Some((digest, _))) => Some(format!("manifest {}", digest)),
        _ => None,
    }
}

/// Whether this bundle is the build a rollback moved away from (`rollback` records its
/// marker in `failed`). Such a build is not deployed again by itself: retrying it on
/// every launch would restart a working daemon each time. A different bundle (a fix,
/// or a version back to the one rolled back to) is not affected; reinstalling that same
/// build on purpose needs the `failed` file removed.
pub fn bundle_failed_before(resource_dir: &Path, root: &Path) -> bool {
    match (bundle_marker(resource_dir), fs::read_to_string(root.join("failed"))) {
        (Some(want), Ok(failed)) => failed.trim() == want,
        _ => false,
    }
}

/// Forget the failed build `rollback` recorded (the rolled-back-to build does not start
/// either, so the failure was not that build's).
pub fn clear_failed(root: &Path) {
    let _ = fs::remove_file(root.join("failed"));
}

/// Whether this app's bundled backend should replace the one `current` runs even
/// though the versions match: a rebuilt app of the same version carries a new build,
/// and comparing versions alone never deploys it. True only when the bundle has a
/// manifest AND the runtime was deployed by an app (its `.deployed` names a manifest)
/// AND the two differ AND the bundle did not fail before (`bundle_failed_before`).
/// A runtime with no marker came from dev tooling (`prod.sh`, whose rsync does not
/// carry one) and is left alone, so an installed app never puts its bundle over a
/// newer dev deploy; a bundle without a manifest (a local dev build of the app) never
/// redeploys.
pub fn bundled_build_differs(resource_dir: &Path, root: &Path) -> bool {
    let Some(want) = bundle_marker(resource_dir) else { return false };
    let Some(version) = current_version(root) else { return false };
    if bundle_failed_before(resource_dir, root) {
        return false;
    }
    match marker_of(root, &version) {
        Some(m) => m.starts_with("manifest ") && m != want,
        None => false,
    }
}

/// The decision at a cold start (no daemon answering): does the bundled backend for
/// `version` have to be deployed before the daemon starts? Nothing runnable is current
/// → yes. A newer version is current (`newer_installed`) → no: an older app never
/// replaces it. A bundle that failed before → no. Another version is current → yes (an
/// older one, or one whose order is unknown: the app's version wins, as on the upgrade
/// path). The same version → only a new build (`bundled_build_differs`), or a bundle
/// without a manifest (a dev build of the app, which always redeploys).
pub fn bundle_needs_deploy(resource_dir: &Path, root: &Path, version: &str) -> bool {
    if current_exe(root).is_none() {
        return true;
    }
    if newer_installed(root, version, None).is_some() {
        return false;
    }
    if bundle_failed_before(resource_dir, root) {
        return false;
    }
    let current = current_version(root);
    let same = current.as_deref() == Some(version)
        || current.as_deref() == Some(format!("{}.app-prev", version).as_str());
    if !same {
        return true;
    }
    if bundle_marker(resource_dir).is_none() {
        return true;
    }
    if current.as_deref() != Some(version) {
        return true;     // running the rollback copy and this bundle is not the failed one
    }
    bundled_build_differs(resource_dir, root)
}

/// What the app does about a daemon that answers (`upgrade_decision`).
#[derive(Debug, PartialEq, Eq)]
pub enum Upgrade {
    /// Leave the daemon as it is: this exact build runs, or the bundle failed before.
    Keep,
    /// Deploy the bundled backend: another (older, or unordered) version runs, or the
    /// same version from another build.
    Deploy,
    /// The installed backend (the named version) is newer than the app: keep it and
    /// tell the person the app is older.
    AppOlder(String),
}

/// The decision while a daemon answers, reporting `running` (`"unknown"` when it gave
/// no version): the installed backend newer than the app → `AppOlder`; a bundle that
/// failed before → `Keep`; another version, or the same version from another build
/// (`bundled_build_differs`) → `Deploy`; else `Keep`.
pub fn upgrade_decision(resource_dir: &Path, root: &Path, running: &str, app_version: &str) -> Upgrade {
    if let Some(newer) = newer_installed(root, app_version, Some(running)) {
        return Upgrade::AppOlder(newer);
    }
    if bundle_failed_before(resource_dir, root) {
        return Upgrade::Keep;
    }
    if running != app_version || bundled_build_differs(resource_dir, root) {
        Upgrade::Deploy
    } else {
        Upgrade::Keep
    }
}

/// The installed backend version that is newer than `app_version`, if any: the newest of
/// `running` (what a daemon reports) and the runtime's `current` (only when it has an
/// executable: a daemon not yet restarted into a new deploy, or not answering, still
/// has it installed). None when nothing is newer or no order is known
/// (`compare_versions`), so the earlier rules decide.
pub fn newer_installed(root: &Path, app_version: &str, running: Option<&str>) -> Option<String> {
    let current = current_exe(root).and_then(|_| current_version(root));
    [running.map(str::to_string), current].into_iter().flatten()
        .filter(|v| compare_versions(v, app_version) == Some(std::cmp::Ordering::Greater))
        .reduce(|a, b| if compare_versions(&b, &a) == Some(std::cmp::Ordering::Greater) { b } else { a })
}

/// Whether this app's launch files (on macOS the launchd wrapper, plist and guardian the
/// cold start writes) may replace the installed ones: not when the runtime is newer than
/// the app (`newer_installed`). Those came with the newer backend, which may need them to
/// start (a wrapper for a later layout, a plist with a later job definition).
pub fn bundle_owns_launch_files(root: &Path, app_version: &str) -> bool {
    newer_installed(root, app_version, None).is_none()
}

/// Whether the installed launch file `installed` stays as it is instead of being written
/// from this app's bundle: only when the runtime is newer than the app
/// (`bundle_owns_launch_files` is false) AND the file exists; a missing one is still
/// written, so the daemon can start at all.
pub fn keeps_installed_launch_file(root: &Path, app_version: &str, installed: &Path) -> bool {
    !bundle_owns_launch_files(root, app_version) && installed.exists()
}

/// The order of two versions, or None when either is not one: an optional leading `v`,
/// dot-separated numbers (a missing part counts as 0), an optional `-prerelease` that
/// ranks below its release (identifiers compared as semver does), and `+build` metadata,
/// which is ignored (the build identity decides between equal versions). The runtime's
/// own `.app-prev` suffix (a same-version rollback copy) is stripped first.
pub fn compare_versions(a: &str, b: &str) -> Option<std::cmp::Ordering> {
    use std::cmp::Ordering;
    fn parse(v: &str) -> Option<(Vec<u64>, Vec<String>)> {
        let v = v.trim();
        let v = v.strip_suffix(".app-prev").unwrap_or(v);
        let v = v.strip_prefix('v').unwrap_or(v);
        let v = v.split('+').next().unwrap_or("");
        let (core, pre) = match v.split_once('-') {
            Some((c, p)) => (c, Some(p)),
            None => (v, None),
        };
        let nums = core.split('.').map(|p| {
            (!p.is_empty() && p.bytes().all(|c| c.is_ascii_digit())).then(|| p.parse::<u64>().ok()).flatten()
        }).collect::<Option<Vec<u64>>>()?;
        let pre = match pre {
            Some(p) if p.is_empty() || p.split('.').any(str::is_empty) => return None,
            Some(p) => p.split('.').map(str::to_string).collect(),
            None => Vec::new(),
        };
        Some((nums, pre))
    }
    let ((na, pa), (nb, pb)) = (parse(a)?, parse(b)?);
    for i in 0..na.len().max(nb.len()) {
        match na.get(i).unwrap_or(&0).cmp(nb.get(i).unwrap_or(&0)) {
            Ordering::Equal => {}
            o => return Some(o),
        }
    }
    // a release ranks above every prerelease of it
    match (pa.is_empty(), pb.is_empty()) {
        (true, true) => return Some(Ordering::Equal),
        (true, false) => return Some(Ordering::Greater),
        (false, true) => return Some(Ordering::Less),
        _ => {}
    }
    for (x, y) in pa.iter().zip(pb.iter()) {
        let o = match (x.parse::<u64>(), y.parse::<u64>()) {
            (Ok(m), Ok(n)) => m.cmp(&n),
            (Ok(_), Err(_)) => Ordering::Less,
            (Err(_), Ok(_)) => Ordering::Greater,
            _ => x.cmp(y),
        };
        if o != Ordering::Equal {
            return Some(o);
        }
    }
    Some(pa.len().cmp(&pb.len()))
}

pub fn current_version(root: &Path) -> Option<String> {
    read_pointer(&root.join("current"))
}

/// The executable the daemon starts: `active/<exe>` when the slot holds one, else
/// `<current>/<exe>` (the version layout, or an install not yet moved into the slots);
/// `<exe>` either name (`backend_exe_in`). The launchd wrapper and
/// `utils/runtime_paths.py` follow the same order.
pub fn current_exe(root: &Path) -> Option<PathBuf> {
    backend_exe_in(&root.join(ACTIVE))
        .or_else(|| backend_exe_in(&root.join(current_version(root)?)))
}

/// Remove every dir but `keep`: other versions and dev tooling's `active.prev` (dirs
/// starting with a dot are staging and left alone).
fn prune(root: &Path, keep: &[String]) -> Result<()> {
    for entry in fs::read_dir(root)? {
        let entry = entry?;
        let name = entry.file_name().to_string_lossy().to_string();
        if entry.file_type()?.is_dir() && !name.starts_with('.') && !keep.iter().any(|k| *k == name) {
            let _ = fs::remove_dir_all(entry.path());
        }
    }
    Ok(())
}

/// The name a copy leaving `active/` is kept under: its `current` value, else the
/// first word of its `.version` (a dev deploy may not have written `current`).
fn active_name(root: &Path) -> String {
    current_version(root)
        .or_else(|| fs::read_to_string(root.join(ACTIVE).join(".version")).ok()
            .and_then(|t| t.split_whitespace().next().map(str::to_string))
            .filter(|v| valid_version(v)))
        .unwrap_or_else(|| "unknown".to_string())
}

/// Rename `src` into `active/`. `rotate`: the running copy goes to `previous/` under
/// that name (the old `previous/` is dropped); None: the running copy is dropped and
/// `previous/` stays. A failed rename puts the slots back as they were.
fn install_slot(root: &Path, src: &Path, rotate: Option<&str>) -> Result<()> {
    let (active, prev, retired) = (root.join(ACTIVE), root.join(PREVIOUS), root.join(".retired"));
    remove_path(&retired)?;
    let had_active = active.exists();
    let rotating = rotate.is_some() && had_active;
    let mut moved_prev = false;
    if let (Some(name), true) = (rotate, had_active) {
        write_atomic(&active.join(SLOT), name)?;
        if fs::symlink_metadata(&prev).is_ok() {
            fs::rename(&prev, &retired)?;
            moved_prev = true;
        }
        if let Err(e) = fs::rename(&active, &prev) {
            if moved_prev {
                let _ = fs::rename(&retired, &prev);
            }
            return Err(e.into());
        }
    } else if had_active {
        fs::rename(&active, &retired)?;
    }
    if let Err(e) = fs::rename(src, &active) {
        if rotating {
            let _ = fs::rename(&prev, &active);
            if moved_prev {
                let _ = fs::rename(&retired, &prev);
            }
        } else if had_active {
            let _ = fs::rename(&retired, &active);
        }
        return Err(RuntimeError(format!("moving {} into {}: {}", src.display(), active.display(), e)));
    }
    let _ = remove_path(&retired);
    Ok(())
}

/// Swap `active/` and `previous/`; the copy leaving `active/` is kept as `name`. A
/// failed rename puts them back.
fn swap_slots(root: &Path, name: &str) -> Result<()> {
    let (active, prev, tmp) = (root.join(ACTIVE), root.join(PREVIOUS), root.join(".swap"));
    if !active.exists() {
        return Ok(fs::rename(&prev, &active)?);
    }
    remove_path(&tmp)?;
    write_atomic(&active.join(SLOT), name)?;
    fs::rename(&active, &tmp)?;
    if let Err(e) = fs::rename(&prev, &active) {
        let _ = fs::rename(&tmp, &active);
        return Err(e.into());
    }
    if let Err(e) = fs::rename(&tmp, &prev) {
        let _ = fs::rename(&active, &prev);
        let _ = fs::rename(&tmp, &active);
        return Err(e.into());
    }
    Ok(())
}

/// Move an install from before the slots into them: the version `current` names
/// becomes `active/`, the one the `previous` file names becomes `previous/` (its name in
/// `previous/.slot`); a `previous` file naming nothing deployed is removed. Returns
/// whether anything moved. Idempotent. Only where no daemon runs from those dirs.
pub fn migrate_to_active(root: &Path) -> Result<bool> {
    let mut moved = false;
    let prev = root.join(PREVIOUS);
    if prev.is_file() {
        let name = read_pointer(&prev)
            .filter(|p| current_version(root).as_deref() != Some(p.as_str()))
            .filter(|p| has_backend(&root.join(p)));
        fs::remove_file(&prev)?;
        if let Some(p) = name {
            let src = root.join(&p);
            let r = write_atomic(&src.join(SLOT), &p)
                .and_then(|_| fs::rename(&src, &prev).map_err(RuntimeError::from));
            if let Err(e) = r {
                let _ = write_atomic(&prev, &p);   // as it was
                return Err(e);
            }
            moved = true;
        }
    }
    if !root.join(ACTIVE).is_dir() {
        if let Some(cur) = current_version(root) {
            let src = root.join(&cur);
            if has_backend(&src) {
                fs::rename(&src, root.join(ACTIVE))?;
                moved = true;
            }
        }
    }
    Ok(moved)
}

/// Make `version` the one in `active/` (the slot layout, see the module docs): the
/// copy deployed in `<version>/`, or the one in `previous/` (then the two swap). Writes
/// `current` and prunes every other version dir. Only where no daemon runs from the
/// runtime: the swap renames the dir the daemon runs from.
pub fn switch_current(root: &Path, version: &str) -> Result<()> {
    if !valid_version(version) {
        return Err(RuntimeError(format!("invalid version {:?}", version)));
    }
    migrate_to_active(root)?;
    let staged = root.join(version);
    let old = current_version(root);
    if has_backend(&staged) {
        let running_ok = has_backend(&root.join(ACTIVE));
        let same = old.as_deref() == Some(version);
        let manifest_build = fs::read_to_string(staged.join(".deployed"))
            .map(|m| m.trim().starts_with("manifest ")).unwrap_or(false);
        // a broken copy, or the same version rebuilt without a manifest (a dev build),
        // is replaced: it never displaces the real `previous/`
        let name = if same { format!("{}.app-prev", version) } else { active_name(root) };
        install_slot(root, &staged, (running_ok && (!same || manifest_build)).then_some(name.as_str()))?;
    } else if old.as_deref() == Some(version) && has_backend(&root.join(ACTIVE)) {
        // already running this copy
    } else if previous_version(root).as_deref() == Some(version)
        && has_backend(&root.join(PREVIOUS))
    {
        swap_slots(root, &active_name(root))?;
    } else {
        return Err(RuntimeError(format!("{} is not deployed", version)));
    }
    write_atomic(&root.join("current"), version)?;
    prune(root, &[ACTIVE.to_string(), PREVIOUS.to_string()])
}

/// The version layout (Windows, Linux): point `current` at `version` (already
/// deployed), keep the old one as `previous`, and remove every other version dir.
pub fn switch_pointer(root: &Path, version: &str) -> Result<()> {
    if !valid_version(version) || !has_backend(&root.join(version)) {
        return Err(RuntimeError(format!("{} is not deployed", version)));
    }
    let old = current_version(root);
    if let Some(o) = old.as_deref().filter(|o| *o != version) {
        write_atomic(&root.join(PREVIOUS), o)?;
    }
    write_atomic(&root.join("current"), version)?;
    let keep: Vec<String> = [Some(version.to_string()), read_pointer(&root.join(PREVIOUS))]
        .into_iter().flatten().collect();
    prune(root, &keep)
}

/// Put the previous copy back; returns the version now current. The build rolled back
/// from is recorded in `failed` (`bundle_failed_before`). With the slots, `active/` and
/// `previous/` swap; in the version layout `current` points at `previous`.
pub fn rollback(root: &Path) -> Result<String> {
    let prev = previous_version(root)
        .ok_or_else(|| RuntimeError("no previous runtime to roll back to".into()))?;
    let slots = root.join(PREVIOUS).is_dir() || root.join(ACTIVE).is_dir();
    let prev_dir = if slots { root.join(PREVIOUS) } else { root.join(&prev) };
    if !has_backend(&prev_dir) {
        return Err(RuntimeError(format!("previous runtime {} is gone", prev)));
    }
    let cur = current_version(root);
    if let Some(m) = cur.as_deref().and_then(|c| marker_of(root, c))
        .filter(|m| m.starts_with("manifest "))
    {
        write_atomic(&root.join("failed"), &m)?;
    }
    if slots {
        swap_slots(root, &active_name(root))?;
    } else if let Some(c) = &cur {
        write_atomic(&root.join(PREVIOUS), c)?;
    }
    write_atomic(&root.join("current"), &prev)?;
    Ok(prev)
}

/// No runtime version is current any more, so the launchd wrapper starts the legacy
/// `~/.swarm-ai/daemon/` again (a failed upgrade from it): the copy in `active/` goes
/// back to `<version>/` and `current` is removed.
pub fn drop_current(root: &Path) -> Result<()> {
    let active = root.join(ACTIVE);
    if active.is_dir() {
        match current_version(root).map(|c| root.join(c)).filter(|d| !d.exists()) {
            Some(d) => fs::rename(&active, d)?,
            None => fs::remove_dir_all(&active)?,
        }
    }
    remove_path(&root.join("current"))
}

#[cfg(test)]
mod tests {
    use super::*;

    // ── the version layout (Windows, Linux): the daemon runs <version>/ ────────────

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("swarm-rt-{}-{}", name, std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    fn bundle(dir: &Path, body: &[u8], with_manifest: bool) {
        bundle_as(dir, body, with_manifest, exe_name());
    }

    /// An installer's resource dir whose backend executable is named `exe` (a build from
    /// before the rename: `legacy_exe_name()`). The resource dir keeps its name.
    fn bundle_as(dir: &Path, body: &[u8], with_manifest: bool, exe: &str) {
        let be = dir.join("python-backend");
        let _ = fs::remove_dir_all(&be);
        fs::create_dir_all(be.join("_internal")).unwrap();
        fs::write(be.join(exe), body).unwrap();
        fs::write(be.join("_internal").join("lib.so"), b"lib").unwrap();
        fs::write(dir.join("seed.db"), b"seed").unwrap();
        if with_manifest {
            let files = serde_json::json!({"files": [
                {"path": format!("python-backend/{}", exe),
                 "sha256": sha256_file(&be.join(exe)).unwrap()},
                {"path": "python-backend/_internal/lib.so",
                 "sha256": sha256_file(&be.join("_internal/lib.so")).unwrap()},
                {"path": "seed.db", "sha256": sha256_file(&dir.join("seed.db")).unwrap()}]});
            fs::write(dir.join("install-manifest.json"), files.to_string()).unwrap();
        }
    }

    #[test]
    fn deploy_switch_reuse_and_rollback() {
        let base = tmp("flow");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        let d1 = deploy(&res, &root, "1.0.0").unwrap();
        assert!(d1.join(exe_name()).is_file() && d1.join("resources/seed.db").is_file());
        switch_pointer(&root, "1.0.0").unwrap();
        assert_eq!(current_exe(&root).unwrap(), d1.join(exe_name()));
        // same build again: reused, not recopied
        fs::write(d1.join("touched"), b"x").unwrap();
        deploy(&res, &root, "1.0.0").unwrap();
        assert!(d1.join("touched").is_file());
        // upgrade, then rollback
        bundle(&res, b"v2", true);
        deploy(&res, &root, "2.0.0").unwrap();
        switch_pointer(&root, "2.0.0").unwrap();
        assert_eq!(current_version(&root).as_deref(), Some("2.0.0"));
        assert_eq!(rollback(&root).unwrap(), "1.0.0");
        assert_eq!(current_version(&root).as_deref(), Some("1.0.0"));
        // a third version prunes everything but current + previous
        deploy(&res, &root, "3.0.0").unwrap();
        switch_pointer(&root, "3.0.0").unwrap();
        assert!(root.join("1.0.0").is_dir() && root.join("3.0.0").is_dir());
        assert!(!root.join("2.0.0").exists());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_same_version_rebuild_is_detected_only_over_an_app_deploy() {
        let base = tmp("rebuild");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        // the build that is running: nothing to do
        assert!(!bundled_build_differs(&res, &root));
        // the app is rebuilt with the same version: its bundle is a new build
        bundle(&res, b"v1-rebuilt", true);
        assert!(bundled_build_differs(&res, &root));
        // deploying it makes them match again; the running copy stays as the rollback
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        assert_eq!(fs::read(root.join("1.0.0").join(exe_name())).unwrap(), b"v1-rebuilt");
        assert!(!bundled_build_differs(&res, &root));
        assert_eq!(rollback(&root).unwrap(), "1.0.0.app-prev");
        assert_eq!(fs::read(root.join("1.0.0.app-prev").join(exe_name())).unwrap(), b"v1");
        // the rolled-back build is not retried on the next launch
        assert!(!bundled_build_differs(&res, &root));
        switch_pointer(&root, "1.0.0").unwrap();
        // a dev deploy (prod.sh) leaves no marker: an app never overwrites it
        fs::remove_file(root.join("1.0.0/.deployed")).unwrap();
        bundle(&res, b"v1-older-app", true);
        assert!(!bundled_build_differs(&res, &root));
        // an app build without a manifest never redeploys; nor without a runtime
        fs::write(root.join("1.0.0/.deployed"), "manifest something-else").unwrap();
        fs::remove_file(res.join("install-manifest.json")).unwrap();
        assert!(!bundled_build_differs(&res, &root));
        bundle(&res, b"v1", true);
        assert!(!bundled_build_differs(&res, &base.join("no-runtime")));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn the_cold_start_deploys_only_what_is_missing_new_or_not_failed() {
        let base = tmp("cold");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        // nothing deployed yet
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        // this exact build runs
        assert!(!bundle_needs_deploy(&res, &root, "1.0.0"));
        // another version is current: the app's version wins
        assert!(bundle_needs_deploy(&res, &root, "2.0.0"));
        // a rebuild of the same version
        bundle(&res, b"v1-rebuilt", true);
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        // it fails verification and is rolled back: not deployed again, not even cold
        assert_eq!(rollback(&root).unwrap(), "1.0.0.app-prev");
        assert!(bundle_failed_before(&res, &root));
        assert!(!bundle_needs_deploy(&res, &root, "1.0.0"));
        assert!(!bundled_build_differs(&res, &root));
        // cleared when the rollback target does not start either: retried again
        clear_failed(&root);
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        fs::write(root.join("failed"), marker_of(&root, "1.0.0").unwrap()).unwrap();
        assert!(!bundle_needs_deploy(&res, &root, "1.0.0"));
        // a fixed build of the same version replaces the rollback copy
        bundle(&res, b"v1-fixed", true);
        assert!(!bundle_failed_before(&res, &root));
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        // an older app is never deployed over it, not even as "another version"
        assert!(!bundle_needs_deploy(&res, &root, "0.9.0"));
        // a dev deploy of the same version (no marker) is left alone
        switch_pointer(&root, "1.0.0").unwrap();
        fs::remove_file(root.join("1.0.0/.deployed")).unwrap();
        assert!(!bundle_needs_deploy(&res, &root, "1.0.0"));
        // a dev build of the app (no manifest) redeploys, as it always did
        fs::remove_file(res.join("install-manifest.json")).unwrap();
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        // the current dir lost its executable: repair
        bundle(&res, b"v1-fixed", true);
        fs::remove_file(root.join("1.0.0").join(exe_name())).unwrap();
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_broken_or_dev_copy_is_replaced_without_displacing_previous() {
        let base = tmp("repair");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"old", true);
        deploy(&res, &root, "0.9.0").unwrap();
        switch_pointer(&root, "0.9.0").unwrap();
        bundle(&res, b"v1", true);
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        // the running copy lost its executable: a repair deploy replaces it in place
        fs::remove_file(root.join("1.0.0").join(exe_name())).unwrap();
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        assert!(!root.join("1.0.0.app-prev").exists());
        assert_eq!(read_pointer(&root.join("previous")).as_deref(), Some("0.9.0"));
        // a build without a manifest redeploys each time; it never rotates `previous`
        fs::remove_file(res.join("install-manifest.json")).unwrap();
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        assert!(!root.join("1.0.0.app-prev").exists());
        assert_eq!(read_pointer(&root.join("previous")).as_deref(), Some("0.9.0"));
        assert!(root.join("0.9.0").join(exe_name()).is_file());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_file_that_does_not_match_the_manifest_is_refused() {
        let base = tmp("bad");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        fs::write(res.join("python-backend/_internal/lib.so"), b"tampered").unwrap();
        let err = deploy(&res, &root, "1.0.0").unwrap_err();
        assert!(err.0.contains("does not match"), "{}", err);
        assert!(!root.join("1.0.0").exists() && !root.join(".staging-1.0.0").exists());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn no_backend_or_bad_version_is_an_error_and_switch_needs_a_deploy() {
        let base = tmp("none");
        let root = base.join("runtime");
        assert!(deploy(&base, &root, "1.0.0").unwrap_err().0.contains("no backend"));
        let res = base.join("res");
        bundle(&res, b"v1", false);
        assert!(deploy(&res, &root, "../x").is_err());
        assert!(deploy(&res, &root, "1.0.0").is_ok());       // dev build: no manifest
        assert!(switch_pointer(&root, "9.9.9").is_err());
        assert!(rollback(&root).is_err());
        let _ = fs::remove_dir_all(&base);
    }

    // ── the slot layout (macOS, FIXED_PATH): the daemon always runs active/ ──────────

    fn body(p: &Path) -> Vec<u8> {
        fs::read(p.join(exe_name())).unwrap()
    }

    #[test]
    fn fixed_path_deploy_update_and_rollback() {
        let base = tmp("slots");
        let (res, root) = (base.join("res"), base.join("runtime"));
        let (active, prev) = (root.join("active"), root.join("previous"));
        bundle(&res, b"v1", true);
        let exe = install(&res, &root, "1.0.0", true).unwrap();
        assert_eq!(exe, active.join(exe_name()));
        assert_eq!(current_exe(&root).unwrap(), active.join(exe_name()));
        assert_eq!(current_version(&root).as_deref(), Some("1.0.0"));
        assert!(active.join("resources/seed.db").is_file() && !root.join("1.0.0").exists());
        // the same build again: reused in place, not recopied
        fs::write(active.join("touched"), b"x").unwrap();
        assert_eq!(install(&res, &root, "1.0.0", true).unwrap(), active.join(exe_name()));
        assert!(active.join("touched").is_file());
        // a second update: the running copy becomes the rollback copy
        bundle(&res, b"v2", true);
        let v2_marker = bundle_marker(&res).unwrap();
        assert!(bundle_needs_deploy(&res, &root, "2.0.0"));
        assert_eq!(install(&res, &root, "2.0.0", true).unwrap(), active.join(exe_name()));
        assert_eq!(body(&active), b"v2");
        assert_eq!(body(&prev), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0"));
        assert_eq!(current_version(&root).as_deref(), Some("2.0.0"));
        assert!(!bundle_needs_deploy(&res, &root, "2.0.0"));
        // rollback: the slots swap, the path the daemon runs stays the same
        assert_eq!(rollback(&root).unwrap(), "1.0.0");
        assert_eq!(current_exe(&root).unwrap(), active.join(exe_name()));
        assert_eq!(body(&active), b"v1");
        assert_eq!(body(&prev), b"v2");
        assert_eq!(current_version(&root).as_deref(), Some("1.0.0"));
        assert_eq!(fs::read_to_string(root.join("failed")).unwrap().trim(), v2_marker);
        assert!(bundle_failed_before(&res, &root) && !bundle_needs_deploy(&res, &root, "2.0.0"));
        // the next update: the version dirs left over are pruned, the slots never
        fs::create_dir_all(root.join("0.5.0")).unwrap();
        fs::write(root.join("0.5.0").join(exe_name()), b"old").unwrap();
        bundle(&res, b"v3", true);
        install(&res, &root, "3.0.0", true).unwrap();
        assert_eq!(body(&active), b"v3");
        assert_eq!(body(&prev), b"v1");
        let mut dirs: Vec<String> = fs::read_dir(&root).unwrap().flatten()
            .filter(|e| e.file_type().unwrap().is_dir())
            .map(|e| e.file_name().to_string_lossy().to_string()).collect();
        dirs.sort();
        assert_eq!(dirs, ["active", "previous"]);
        // switching back to the copy in previous/ swaps the slots
        switch_current(&root, "1.0.0").unwrap();
        assert_eq!(body(&active), b"v1");
        assert_eq!(body(&prev), b"v3");
        assert_eq!(previous_version(&root).as_deref(), Some("3.0.0"));
        // a rebuild of the running version, with a copy a switch left staged in 1.0.0/:
        // the slots keep the running copy, the version layout's `.app-prev` never applies
        fs::create_dir_all(root.join("1.0.0")).unwrap();
        fs::write(root.join("1.0.0").join(exe_name()), b"stale").unwrap();
        bundle(&res, b"v1-again", true);
        install(&res, &root, "1.0.0", true).unwrap();
        assert_eq!(body(&active), b"v1-again");
        assert_eq!(body(&prev), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0.app-prev"));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn an_old_layout_install_moves_into_active() {
        let base = tmp("migrate");
        let (res, root) = (base.join("res"), base.join("runtime"));
        let (active, prev) = (root.join("active"), root.join("previous"));
        // today's install: runtime/<version>/ + the `current` and `previous` files
        bundle(&res, b"v1", true);
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        bundle(&res, b"v2", true);
        deploy(&res, &root, "2.0.0").unwrap();
        switch_pointer(&root, "2.0.0").unwrap();
        assert!(root.join("previous").is_file() && !active.exists());
        assert_eq!(current_exe(&root).unwrap(), root.join("2.0.0").join(exe_name()));
        // the first start after the update
        assert!(migrate_to_active(&root).unwrap());
        assert_eq!(current_exe(&root).unwrap(), active.join(exe_name()));
        assert_eq!(body(&active), b"v2");
        assert!(prev.is_dir());
        assert_eq!(body(&prev), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0"));
        assert_eq!(current_version(&root).as_deref(), Some("2.0.0"));
        assert!(!root.join("1.0.0").exists() && !root.join("2.0.0").exists());
        assert!(!migrate_to_active(&root).unwrap());     // once
        // it still starts as the build it is: nothing to deploy, nothing differs
        assert!(!bundle_needs_deploy(&res, &root, "2.0.0"));
        assert!(!bundled_build_differs(&res, &root));
        // and it rolls back
        assert_eq!(rollback(&root).unwrap(), "1.0.0");
        assert_eq!(body(&active), b"v1");
        let _ = fs::remove_dir_all(&base);

        // an update straight from today's layout: install migrates, then switches
        let base = tmp("migrate-install");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        bundle(&res, b"v2", true);
        install(&res, &root, "2.0.0", true).unwrap();
        assert_eq!(body(&root.join("active")), b"v2");
        assert_eq!(body(&root.join("previous")), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0"));
        // a `previous` file naming nothing deployed is dropped, not moved
        let base2 = tmp("migrate-dangling");
        let root2 = base2.join("runtime");
        bundle(&base2.join("res"), b"v1", true);
        deploy(&base2.join("res"), &root2, "1.0.0").unwrap();
        switch_pointer(&root2, "1.0.0").unwrap();
        fs::write(root2.join("previous"), "0.1.0").unwrap();
        assert!(migrate_to_active(&root2).unwrap());
        assert!(!root2.join("previous").exists() && root2.join("active").is_dir());
        let _ = fs::remove_dir_all(&base);
        let _ = fs::remove_dir_all(&base2);
    }

    #[test]
    fn a_same_version_rebuild_over_active_keeps_the_running_copy() {
        let base = tmp("slot-rebuild");
        let (res, root) = (base.join("res"), base.join("runtime"));
        let (active, prev) = (root.join("active"), root.join("previous"));
        bundle(&res, b"v1", true);
        install(&res, &root, "1.0.0", true).unwrap();
        assert!(!bundled_build_differs(&res, &root) && !bundle_needs_deploy(&res, &root, "1.0.0"));
        // the app is rebuilt with the same version; a copy staged by a switch that did
        // not finish is still there and is replaced, not taken for the running copy
        bundle(&res, b"v1-rebuilt", true);
        assert!(bundled_build_differs(&res, &root) && bundle_needs_deploy(&res, &root, "1.0.0"));
        fs::create_dir_all(root.join("1.0.0")).unwrap();
        fs::write(root.join("1.0.0").join(exe_name()), b"stale").unwrap();
        install(&res, &root, "1.0.0", true).unwrap();
        assert_eq!(body(&active), b"v1-rebuilt");
        assert_eq!(body(&prev), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0.app-prev"));
        assert!(!bundled_build_differs(&res, &root));
        // it fails and is rolled back: not deployed again, not even cold
        assert_eq!(rollback(&root).unwrap(), "1.0.0.app-prev");
        assert_eq!(body(&active), b"v1");
        assert!(bundle_failed_before(&res, &root));
        assert!(!bundle_needs_deploy(&res, &root, "1.0.0") && !bundled_build_differs(&res, &root));
        // a fixed build of the same version is deployed; the working copy is kept
        bundle(&res, b"v1-fixed", true);
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        install(&res, &root, "1.0.0", true).unwrap();
        assert_eq!(body(&active), b"v1-fixed");
        assert_eq!(body(&prev), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0.app-prev"));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_broken_or_dev_copy_in_active_is_replaced_without_displacing_previous() {
        let base = tmp("slot-repair");
        let (res, root) = (base.join("res"), base.join("runtime"));
        let (active, prev) = (root.join("active"), root.join("previous"));
        bundle(&res, b"old", true);
        install(&res, &root, "0.9.0", true).unwrap();
        bundle(&res, b"v1", true);
        install(&res, &root, "1.0.0", true).unwrap();
        // the running copy lost its executable: repaired in place
        fs::remove_file(active.join(exe_name())).unwrap();
        assert!(bundle_needs_deploy(&res, &root, "1.0.0"));
        install(&res, &root, "1.0.0", true).unwrap();
        assert_eq!(body(&active), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("0.9.0"));
        assert_eq!(body(&prev), b"old");
        // a build without a manifest redeploys each time; it never rotates previous/
        fs::remove_file(res.join("install-manifest.json")).unwrap();
        bundle(&res, b"v1-dev", false);
        install(&res, &root, "1.0.0", true).unwrap();
        assert_eq!(body(&active), b"v1-dev");
        assert_eq!(previous_version(&root).as_deref(), Some("0.9.0"));
        assert_eq!(body(&prev), b"old");
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn a_failed_swap_restores_the_slots() {
        let base = tmp("slot-fail");
        let (res, root) = (base.join("res"), base.join("runtime"));
        let (active, prev) = (root.join("active"), root.join("previous"));
        bundle(&res, b"v1", true);
        install(&res, &root, "1.0.0", true).unwrap();
        bundle(&res, b"v2", true);
        install(&res, &root, "2.0.0", true).unwrap();
        // the rename into active/ fails (its source is gone): both slots are put back
        assert!(install_slot(&root, &root.join("3.0.0"), Some("2.0.0")).is_err());
        assert_eq!(body(&active), b"v2");
        assert_eq!(body(&prev), b"v1");
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0"));
        assert!(install_slot(&root, &root.join("3.0.0"), None).is_err());
        assert_eq!(body(&active), b"v2");
        assert!(!root.join(".retired").exists());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn drop_current_hands_back_to_the_legacy_daemon() {
        let base = tmp("slot-drop");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        install(&res, &root, "1.0.0", true).unwrap();
        drop_current(&root).unwrap();
        assert!(current_exe(&root).is_none() && current_version(&root).is_none());
        assert!(!root.join("active").exists());
        assert_eq!(body(&root.join("1.0.0")), b"v1");     // kept for a later deploy
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn the_pointer_layout_never_creates_active() {
        let base = tmp("pointer");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        assert_eq!(install(&res, &root, "1.0.0", false).unwrap(), root.join("1.0.0").join(exe_name()));
        bundle(&res, b"v2", true);
        assert_eq!(install(&res, &root, "2.0.0", false).unwrap(), root.join("2.0.0").join(exe_name()));
        assert_eq!(read_pointer(&root.join("previous")).as_deref(), Some("1.0.0"));
        assert_eq!(rollback(&root).unwrap(), "1.0.0");
        assert_eq!(current_exe(&root).unwrap(), root.join("1.0.0").join(exe_name()));
        assert!(!root.join("active").exists() && root.join("previous").is_file());
        let _ = fs::remove_dir_all(&base);
    }

    // ── the executable's name: SwarmAI-Agent, a copy named python-backend still runs ──

    #[test]
    fn the_executable_is_swarmai_agent_and_never_the_app_name() {
        assert_eq!(exe_name().trim_end_matches(".exe"), "SwarmAI-Agent");
        assert_eq!(legacy_exe_name().trim_end_matches(".exe"), "python-backend");
        // caller_claim normalises a name (lower case, no .exe, no - _ or space) and treats
        // `swarmai` as the app
        let norm: String = exe_name().to_ascii_lowercase().trim_end_matches(".exe")
            .chars().filter(|c| !matches!(c, '-' | '_' | ' ')).collect();
        assert_ne!(norm, "swarmai");
    }

    #[test]
    fn backend_exe_in_finds_either_name_and_prefers_the_new_one() {
        let d = tmp("names");
        assert!(backend_exe_in(&d).is_none());
        fs::write(d.join(legacy_exe_name()), b"old").unwrap();
        assert_eq!(backend_exe_in(&d).unwrap(), d.join(legacy_exe_name()));
        fs::write(d.join(exe_name()), b"new").unwrap();
        assert_eq!(backend_exe_in(&d).unwrap(), d.join(exe_name()));
        fs::create_dir_all(d.join("dir")).unwrap();
        fs::create_dir_all(d.join("dir").join(exe_name())).unwrap();   // a dir is no executable
        assert!(backend_exe_in(&d.join("dir")).is_none());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn rollback_to_a_previous_slot_holding_python_backend_starts() {
        let base = tmp("legacy-slots");
        let (res, root) = (base.join("res"), base.join("runtime"));
        let (active, prev) = (root.join("active"), root.join("previous"));
        // today's release: its runtime holds python-backend
        bundle_as(&res, b"v1", true, legacy_exe_name());
        assert_eq!(install(&res, &root, "1.0.0", true).unwrap(), active.join(legacy_exe_name()));
        assert!(!bundle_needs_deploy(&res, &root, "1.0.0"));        // the old build is found
        // the update that renames it
        bundle(&res, b"v2", true);
        assert!(bundle_needs_deploy(&res, &root, "2.0.0"));
        assert_eq!(install(&res, &root, "2.0.0", true).unwrap(), active.join(exe_name()));
        assert!(!active.join(legacy_exe_name()).exists());
        assert_eq!(fs::read(prev.join(legacy_exe_name())).unwrap(), b"v1");
        // the new build fails: rollback swaps the old copy back, and it starts
        assert_eq!(rollback(&root).unwrap(), "1.0.0");
        assert_eq!(current_exe(&root).unwrap(), active.join(legacy_exe_name()));
        assert_eq!(fs::read(prev.join(exe_name())).unwrap(), b"v2");
        // switching forward again swaps the slots back
        switch_current(&root, "2.0.0").unwrap();
        assert_eq!(current_exe(&root).unwrap(), active.join(exe_name()));
        let _ = fs::remove_dir_all(&base);

        // an install from before the fixed path and the rename: runtime/<v>/python-backend
        let base = tmp("legacy-migrate");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle_as(&res, b"v1", true, legacy_exe_name());
        deploy(&res, &root, "1.0.0").unwrap();
        switch_pointer(&root, "1.0.0").unwrap();
        assert_eq!(current_exe(&root).unwrap(), root.join("1.0.0").join(legacy_exe_name()));
        assert!(migrate_to_active(&root).unwrap());
        assert_eq!(current_exe(&root).unwrap(), root.join("active").join(legacy_exe_name()));
        bundle(&res, b"v2", true);
        install(&res, &root, "2.0.0", true).unwrap();
        assert_eq!(current_exe(&root).unwrap(), root.join("active").join(exe_name()));
        assert_eq!(previous_version(&root).as_deref(), Some("1.0.0"));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn the_version_layout_starts_and_rolls_back_to_python_backend() {
        let base = tmp("legacy-pointer");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle_as(&res, b"v1", true, legacy_exe_name());
        install(&res, &root, "1.0.0", false).unwrap();
        bundle(&res, b"v2", true);
        assert_eq!(install(&res, &root, "2.0.0", false).unwrap(), root.join("2.0.0").join(exe_name()));
        assert_eq!(rollback(&root).unwrap(), "1.0.0");
        assert_eq!(current_exe(&root).unwrap(), root.join("1.0.0").join(legacy_exe_name()));
        let _ = fs::remove_dir_all(&base);
    }

    // ── version order: an older app never replaces a newer backend ────────────────

    #[test]
    fn versions_are_ordered_numerically_and_unknown_gives_no_order() {
        use std::cmp::Ordering::*;
        assert_eq!(compare_versions("2.8.0", "2.7.0"), Some(Greater));
        assert_eq!(compare_versions("2.10.0", "2.9.9"), Some(Greater));   // not string order
        assert_eq!(compare_versions("2.7.0", "2.8.0"), Some(Less));
        assert_eq!(compare_versions("2.8", "2.8.0"), Some(Equal));
        assert_eq!(compare_versions("v2.8.0", "2.8.0"), Some(Equal));
        assert_eq!(compare_versions("2.8.0+abc", "2.8.0"), Some(Equal));  // build metadata
        assert_eq!(compare_versions("2.8.0.app-prev", "2.8.0"), Some(Equal));
        assert_eq!(compare_versions("2.8.0-beta.1", "2.8.0"), Some(Less));
        assert_eq!(compare_versions("2.8.0-beta.2", "2.8.0-beta.10"), Some(Less));
        assert_eq!(compare_versions("2.8.0-beta", "2.8.0-beta.1"), Some(Less));
        assert_eq!(compare_versions("2.8.0-1", "2.8.0-alpha"), Some(Less));
        assert_eq!(compare_versions("2.8.0-rc.1", "2.7.9"), Some(Greater));
        for bad in ["unknown", "", "2..0", "2.x.0", "2.8.0-", "-1", "2.8.0-a..b"] {
            assert_eq!(compare_versions(bad, "2.8.0"), None, "{:?}", bad);
            assert_eq!(compare_versions("2.8.0", bad), None, "{:?}", bad);
        }
    }

    #[test]
    fn an_older_app_never_replaces_a_newer_runtime() {
        for fixed in [true, false] {
            let base = tmp(&format!("older-app-{}", fixed));
            let (res, root) = (base.join("res"), base.join("runtime"));
            // the daemon was built from source to 2.8.0 (or a newer app installed it)
            bundle(&res, b"v2.8", true);
            let exe = install(&res, &root, "2.8.0", fixed).unwrap();
            // the app installed is still 2.7.0
            bundle(&res, b"v2.7", true);
            // cold start: kept, with the launch files that came with it; a missing one is
            // still written from the bundle
            assert!(!bundle_needs_deploy(&res, &root, "2.7.0"));
            assert!(!bundle_owns_launch_files(&root, "2.7.0"));
            let launch = base.join("swarmai_backend.sh");
            assert!(!keeps_installed_launch_file(&root, "2.7.0", &launch));
            fs::write(&launch, b"#!/bin/bash").unwrap();
            assert!(keeps_installed_launch_file(&root, "2.7.0", &launch));
            assert!(!keeps_installed_launch_file(&root, "2.8.0", &launch));
            assert!(!keeps_installed_launch_file(&root, "2.9.0", &launch));
            // a daemon answers: kept, and the app knows it is older
            assert_eq!(upgrade_decision(&res, &root, "2.8.0", "2.7.0"),
                       Upgrade::AppOlder("2.8.0".to_string()));
            // a daemon that gives no version, or one not yet restarted into the deploy
            assert_eq!(upgrade_decision(&res, &root, "unknown", "2.7.0"),
                       Upgrade::AppOlder("2.8.0".to_string()));
            assert_eq!(upgrade_decision(&res, &root, "2.7.0", "2.7.0"),
                       Upgrade::AppOlder("2.8.0".to_string()));
            // the running daemon is newer still than the runtime: the newest is named
            assert_eq!(upgrade_decision(&res, &root, "2.9.0", "2.7.0"),
                       Upgrade::AppOlder("2.9.0".to_string()));
            // a rollback marker does not hide it
            fs::write(root.join("failed"), "manifest other").unwrap();
            assert_eq!(upgrade_decision(&res, &root, "2.8.0", "2.7.0"),
                       Upgrade::AppOlder("2.8.0".to_string()));
            let _ = fs::remove_file(root.join("failed"));
            // the Windows/Linux spawn and every other caller of install: refused, unchanged
            let err = install(&res, &root, "2.7.0", fixed).unwrap_err();
            assert!(err.0.contains("newer"), "{}", err);
            assert_eq!(current_version(&root).as_deref(), Some("2.8.0"));
            assert_eq!(current_exe(&root).unwrap(), exe);
            assert_eq!(fs::read(&exe).unwrap(), b"v2.8");
            assert!(!root.join("2.7.0").exists());
            assert_eq!(newer_installed(&root, "2.7.0", None).as_deref(), Some("2.8.0"));
            // a dev deploy (prod.sh: no marker) is kept the same way
            let slot = exe.parent().unwrap().to_path_buf();
            fs::remove_file(slot.join(".deployed")).unwrap();
            assert!(!bundle_needs_deploy(&res, &root, "2.7.0"));
            assert!(install(&res, &root, "2.7.0", fixed).is_err());
            // the newer runtime lost its executable: nothing runs, so the app repairs it
            fs::remove_file(&exe).unwrap();
            assert!(newer_installed(&root, "2.7.0", None).is_none());
            assert!(bundle_needs_deploy(&res, &root, "2.7.0"));
            install(&res, &root, "2.7.0", fixed).unwrap();
            assert_eq!(current_version(&root).as_deref(), Some("2.7.0"));
            let _ = fs::remove_dir_all(&base);
        }
    }

    #[test]
    fn a_newer_app_upgrades_and_an_equal_version_follows_the_build() {
        for fixed in [true, false] {
            let base = tmp(&format!("newer-app-{}", fixed));
            let (res, root) = (base.join("res"), base.join("runtime"));
            bundle(&res, b"v2.7", true);
            install(&res, &root, "2.7.0", fixed).unwrap();
            // this exact build runs: nothing to do
            assert_eq!(upgrade_decision(&res, &root, "2.7.0", "2.7.0"), Upgrade::Keep);
            assert!(!bundle_needs_deploy(&res, &root, "2.7.0"));
            // a newer app: upgrades, cold and warm, and from a daemon giving no version
            bundle(&res, b"v2.8", true);
            assert!(bundle_needs_deploy(&res, &root, "2.8.0"));
            assert_eq!(upgrade_decision(&res, &root, "2.7.0", "2.8.0"), Upgrade::Deploy);
            assert_eq!(upgrade_decision(&res, &root, "unknown", "2.8.0"), Upgrade::Deploy);
            assert!(newer_installed(&root, "2.8.0", Some("2.7.0")).is_none());
            assert!(bundle_owns_launch_files(&root, "2.8.0"));
            fs::write(base.join("plist"), b"x").unwrap();
            assert!(!keeps_installed_launch_file(&root, "2.8.0", &base.join("plist")));
            install(&res, &root, "2.8.0", fixed).unwrap();
            assert_eq!(current_version(&root).as_deref(), Some("2.8.0"));
            // the same version from another build: follows bundled_build_differs
            assert_eq!(upgrade_decision(&res, &root, "2.8.0", "2.8.0"), Upgrade::Keep);
            bundle(&res, b"v2.8-rebuilt", true);
            assert!(bundled_build_differs(&res, &root));
            assert_eq!(upgrade_decision(&res, &root, "2.8.0", "2.8.0"), Upgrade::Deploy);
            assert!(bundle_needs_deploy(&res, &root, "2.8.0"));
            // an equal version with build metadata is not "newer"
            assert!(newer_installed(&root, "2.8.0+other", Some("2.8.0")).is_none());
            install(&res, &root, "2.8.0", fixed).unwrap();
            assert_eq!(upgrade_decision(&res, &root, "2.8.0", "2.8.0"), Upgrade::Keep);
            let _ = fs::remove_dir_all(&base);
        }
    }

    #[test]
    fn a_rollback_is_not_taken_for_a_newer_runtime() {
        for fixed in [true, false] {
            let base = tmp(&format!("rollback-order-{}", fixed));
            let (res, root) = (base.join("res"), base.join("runtime"));
            // a newer app upgrades, its build fails and is rolled back to the older one
            bundle(&res, b"v2.7", true);
            install(&res, &root, "2.7.0", fixed).unwrap();
            bundle(&res, b"v2.8", true);
            install(&res, &root, "2.8.0", fixed).unwrap();
            assert_eq!(rollback(&root).unwrap(), "2.7.0");
            assert_eq!(current_version(&root).as_deref(), Some("2.7.0"));
            // the rolled-back build is not retried, and the older daemon is not "newer"
            assert_eq!(upgrade_decision(&res, &root, "2.7.0", "2.8.0"), Upgrade::Keep);
            assert!(!bundle_needs_deploy(&res, &root, "2.8.0"));
            // a fixed build of the newer version still upgrades
            bundle(&res, b"v2.8-fixed", true);
            assert_eq!(upgrade_decision(&res, &root, "2.7.0", "2.8.0"), Upgrade::Deploy);
            install(&res, &root, "2.8.0", fixed).unwrap();
            // a same-version rebuild rolled back: current is `2.8.0.app-prev`, not newer
            bundle(&res, b"v2.8-rebuilt", true);
            install(&res, &root, "2.8.0", fixed).unwrap();
            assert_eq!(rollback(&root).unwrap(), "2.8.0.app-prev");
            assert!(newer_installed(&root, "2.8.0", Some("2.8.0")).is_none());
            assert_eq!(upgrade_decision(&res, &root, "2.8.0", "2.8.0"), Upgrade::Keep);
            assert!(!bundle_needs_deploy(&res, &root, "2.8.0"));
            let _ = fs::remove_dir_all(&base);
        }
    }

    #[test]
    fn slot_names_are_never_versions() {
        let base = tmp("reserved");
        let (res, root) = (base.join("res"), base.join("runtime"));
        bundle(&res, b"v1", true);
        for name in ["active", "previous", "current", "failed"] {
            assert!(deploy(&res, &root, name).is_err(), "{}", name);
            assert!(switch_current(&root, name).is_err(), "{}", name);
        }
        let _ = fs::remove_dir_all(&base);
    }
}
