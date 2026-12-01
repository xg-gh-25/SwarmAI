//! Integrated terminal PTY commands (app-level, NOT a Tauri plugin).
//!
//! Vendored & adapted from `Tnze/tauri-plugin-pty` (MIT License, © Tnze) —
//! https://github.com/Tnze/tauri-plugin-pty. We copy the ~7 portable-pty glue
//! commands directly as APP-LEVEL `#[tauri::command]`s (registered in
//! `lib.rs`'s existing `generate_handler!`) instead of depending on the crate,
//! for three reasons:
//!   1. The upstream crate is a small (21★, "developing") niche dependency; we
//!      prefer to own ~180 lines of trivial portable-pty glue than pin our app
//!      to its release cadence.
//!   2. As app-level commands we SKIP the entire Tauri v2 plugin permission
//!      scaffolding (`build.rs` + `links=` + `permissions/` codegen). App
//!      commands inherit `core:default` — no `pty:default` capability to
//!      misconfigure (killed Gate-1 finding H3).
//!   3. `portable-pty` (the real PTY engine, by the wezterm team) IS depended
//!      on — it is not vendorable and is the industry standard.
//!
//! Design invariants (this is the HUMAN's terminal, not the AI's):
//!   - PTY lives in the Tauri app process, never in the Python daemon → a
//!     `swarm daemon restart` from a terminal never self-kills the terminal.
//!   - No dangerous-command gating here — that gate is for the AI agent; the
//!     human owns this shell.
//!   - Every session is reaped on `pty_kill` / window close (no orphan shells).
//!
//! Command surface (all async, all keyed by a u32 session handle):
//!   pty_spawn → pty_read (poll) / pty_write / pty_resize / pty_kill /
//!   pty_exitstatus / pty_get_all_pids
//! The frontend (`services/pty.ts`) wraps `pty_read` in a poll loop and exposes
//! an xterm-friendly `onData`/`write`/`resize`/`kill` IPty interface.

use std::{
    collections::BTreeMap,
    ffi::OsString,
    sync::{
        atomic::{AtomicU32, Ordering},
        Arc,
    },
};

use portable_pty::{native_pty_system, Child, ChildKiller, CommandBuilder, MasterPty, PtyPair, PtySize};
use tauri::async_runtime::{Mutex, RwLock};

use crate::pty_pump::OutputPump;

/// Most bytes one `pty_read` returns, and how long it waits for more output once
/// some arrived (pty_pump: a burst becomes one IPC call; an echo waits ≤ this).
const READ_MAX: usize = 256 * 1024;
const READ_LINGER: std::time::Duration = std::time::Duration::from_millis(4);

/// Opaque handle for one PTY session (monotonic, process-local).
pub type PtyHandler = u32;

/// Resolve the working directory for a new PTY.
///
/// When the caller supplies a non-empty `cwd` (e.g. the WorkspaceExplorer
/// right-click "Open terminal here" passes a project dir), that path always
/// wins. When it is absent or empty (the default bottom-panel / nav-icon
/// "new terminal"), default to the daemon workspace `<home>/.swarm-ai/SwarmWS`
/// — the dir the Explorer is rooted at and the #1 use case (manage SwarmWS,
/// build Swarm projects). `<home>` comes from `terminal_home`; falls back to `.`
/// only if no home directory is known.
///
/// Resolved HERE in Rust (not the frontend) because Rust reads the home
/// directory deterministically and it avoids an async round-trip on the frontend.
fn resolve_default_cwd(cwd: Option<String>) -> String {
    if let Some(c) = cwd {
        if !c.trim().is_empty() {
            return c;
        }
    }
    match terminal_home(cfg!(windows), |k| std::env::var(k).ok()) {
        Some(home) => {
            // Prefer the daemon workspace, but only if it EXISTS. portable-pty
            // passes cwd to the child's chdir, which fails (ENOENT) on a missing
            // dir — so a not-yet-created SwarmWS would make every default
            // terminal fail to spawn. Fall back to the home dir (always present)
            // when the workspace dir isn't there yet. (Adversarial: multi-specialist
            // confirmed fresh-install ENOENT risk.)
            let ws = std::path::Path::new(&home).join(".swarm-ai").join("SwarmWS");
            if ws.is_dir() {
                ws.to_string_lossy().to_string()
            } else {
                home
            }
        }
        None => ".".to_string(),
    }
}

/// The user's home directory for a new terminal: on Windows `USERPROFILE` first
/// (`HOME` is usually unset there), then `HOME`; elsewhere `HOME`. Empty values
/// are skipped. `var` reads one environment variable (injected for tests).
fn terminal_home(windows: bool, var: impl Fn(&str) -> Option<String>) -> Option<String> {
    let keys: &[&str] = if windows { &["USERPROFILE", "HOME"] } else { &["HOME"] };
    keys.iter().filter_map(|k| var(k)).find(|v| !v.is_empty())
}

/// The shell a new terminal starts when the frontend names none: on macOS/Linux
/// [`user_shell`]; on Windows `powershell.exe`.
#[tauri::command]
pub fn default_shell() -> String {
    #[cfg(windows)]
    {
        "powershell.exe".to_string()
    }
    #[cfg(not(windows))]
    {
        user_shell()
    }
}

/// Shells tried in order when `$SHELL` is unset or names no file. macOS starts
/// with zsh (its default login shell, where a Mac user's PATH setup lives);
/// Linux and the other Unixes start with bash, which they ship (zsh often not).
#[cfg(target_os = "macos")]
const UNIX_FALLBACK_SHELLS: &[&str] = &["/bin/zsh", "/bin/bash", "/bin/sh"];
#[cfg(not(target_os = "macos"))]
const UNIX_FALLBACK_SHELLS: &[&str] = &["/bin/bash", "/bin/sh"];

/// The user's shell on macOS/Linux: `$SHELL` if it names an existing file, else
/// the first existing [`UNIX_FALLBACK_SHELLS`] entry. The one place the desktop
/// shell decides this: the integrated terminal and the login-shell probes in
/// lib.rs (PATH capture, node/python version checks) all call it.
#[cfg_attr(windows, allow(dead_code))]
pub(crate) fn user_shell() -> String {
    pick_unix_shell(
        std::env::var("SHELL").ok(),
        UNIX_FALLBACK_SHELLS,
        |p| std::path::Path::new(p).is_file(),
    )
}

/// `$SHELL` when it names an existing file, else the first existing of
/// `fallbacks` (`/bin/sh` if none is found). `exists` is injected for tests.
#[cfg_attr(windows, allow(dead_code))]
fn pick_unix_shell(shell: Option<String>, fallbacks: &[&str], exists: impl Fn(&str) -> bool) -> String {
    if let Some(s) = shell {
        if !s.trim().is_empty() && exists(&s) {
            return s;
        }
    }
    fallbacks
        .iter()
        .find(|c| exists(c))
        .copied()
        .unwrap_or("/bin/sh")
        .to_string()
}

/// Build the environment overlay applied to a new PTY on top of the inherited
/// base env (portable-pty seeds the child from this process's env).
///
/// - **TERM** is FORCE-set to `xterm-256color`: the terminal emulator (xterm.js)
///   owns TERM, and a GUI-launched .app inherits no TERM — without it zsh/ls/git
///   skip auto-coloring and the terminal is flat monochrome (the bug this fixes).
/// - **COLORTERM=truecolor** advertises 24-bit color for tools that check it.
/// - **LANG** is set to a UTF-8 locale ONLY IF the caller/base didn't provide one
///   (don't clobber a user's own locale).
/// - Caller-passed `env` entries are preserved; TERM/COLORTERM intentionally
///   override (the emulator is authoritative for these), LANG defers to the caller.
fn build_pty_env(mut env: BTreeMap<String, String>) -> BTreeMap<String, String> {
    // Set a UTF-8 LANG only if NEITHER the caller NOR the inherited process env
    // already provides one — so we never clobber a user's real locale (the
    // inherited value is applied by portable-pty's base env; our insert would
    // otherwise overwrite it by key). Gate-2: checking only the caller map made
    // the "don't clobber" comment untrue for the base-env case.
    if !env.contains_key("LANG") && std::env::var_os("LANG").is_none() {
        env.insert("LANG".to_string(), "en_US.UTF-8".to_string());
    }
    // Force color-capable terminal identity (the emulator owns TERM — a stale
    // inherited TERM, e.g. "dumb", must not win). portable-pty's env() dedups by
    // key and overwrites the base entry, so these values are authoritative.
    env.insert("TERM".to_string(), "xterm-256color".to_string());
    env.insert("COLORTERM".to_string(), "truecolor".to_string());
    env
}

/// A single live PTY session: the master side (resize), the child process, its
/// killer, the writer onto the master, and the pump its output is read from. The
/// parent's child-side (pts) handle is dropped once the child holds it (portable-pty's own
/// guidance; nothing here uses it).
struct Session {
    master: Mutex<Box<dyn MasterPty + Send>>,
    child: Mutex<Box<dyn Child + Send + Sync>>,
    child_killer: Mutex<Box<dyn ChildKiller + Send + Sync>>,
    writer: Mutex<Box<dyn std::io::Write + Send>>,
    output: Arc<OutputPump>,
}

/// App-managed registry of all live PTY sessions. Registered via
/// `app.manage(TerminalState::default())` in `lib.rs` setup().
#[derive(Default)]
pub struct TerminalState {
    session_id: AtomicU32,
    sessions: RwLock<BTreeMap<PtyHandler, Arc<Session>>>,
}

/// Spawn a shell/command in a fresh PTY and return its session handle.
///
/// `file` is the program (e.g. the login shell `zsh`), `args` its arguments
/// (e.g. `["-l"]` so the login profile PATH — brazil/swarm/toolbox — loads),
/// `cwd` the working directory (a Swarm Project dir when opened via the
/// explorer right-click), `env` extra environment variables.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn pty_spawn(
    file: String,
    args: Vec<String>,
    cols: u16,
    rows: u16,
    cwd: Option<String>,
    env: BTreeMap<String, String>,
    state: tauri::State<'_, TerminalState>,
) -> Result<PtyHandler, String> {
    let pty_system = native_pty_system();
    let pair = pty_system
        .openpty(PtySize {
            rows,
            cols,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| e.to_string())?;
    let writer = pair.master.take_writer().map_err(|e| e.to_string())?;
    let reader = pair.master.try_clone_reader().map_err(|e| e.to_string())?;

    let mut cmd = CommandBuilder::new(file);
    cmd.args(args);
    // Default to $HOME/.swarm-ai/SwarmWS when no cwd is supplied (a passed
    // non-empty cwd always wins). See resolve_default_cwd.
    cmd.cwd(OsString::from(resolve_default_cwd(cwd)));
    // A Finder/Dock-launched macOS .app inherits the launchd GUI-session env,
    // which has NO $TERM. portable-pty seeds the child env from THIS process's
    // env (get_base_env → std::env::vars_os), so the shell inherits that
    // TERM-less env → zsh/ls/git see no color-capable terminal and render
    // everything flat monochrome (command vs output indistinguishable). Force a
    // color-capable TERM here (the emulator owns TERM). See build_pty_env.
    for (k, v) in build_pty_env(env).iter() {
        cmd.env(OsString::from(k), OsString::from(v));
    }
    let child = pair.slave.spawn_command(cmd).map_err(|e| e.to_string())?;
    let child_killer = child.clone_killer();
    let handler = state.session_id.fetch_add(1, Ordering::Relaxed);
    // The child holds the child-side (pts) handle now; the parent has no use for its copy. (The
    // destructured names are portable-pty's PtyPair fields.)
    let PtyPair { master, slave } = pair;
    drop(slave);

    let session = Arc::new(Session {
        master: Mutex::new(master),
        child: Mutex::new(child),
        child_killer: Mutex::new(child_killer),
        writer: Mutex::new(writer),
        output: OutputPump::start(reader),
    });
    state.sessions.write().await.insert(handler, session);
    Ok(handler)
}

/// Write user input (keystrokes) to the PTY's stdin. Proves real interactivity.
#[tauri::command]
pub async fn pty_write(
    pid: PtyHandler,
    data: String,
    state: tauri::State<'_, TerminalState>,
) -> Result<(), String> {
    let session = state
        .sessions
        .read()
        .await
        .get(&pid)
        .ok_or("Unavailable pid")?
        .clone();
    session
        .writer
        .lock()
        .await
        .write_all(data.as_bytes())
        .map_err(|e| e.to_string())?;
    Ok(())
}

/// Read the PTY's buffered output (pty_pump: up to READ_MAX bytes, after lingering
/// READ_LINGER for more once some arrived). Returns the raw bytes as a Tauri IPC
/// binary Response (the frontend decodes UTF-8). `Err("EOF")` signals the PTY
/// has closed so the frontend poll loop stops. The frontend calls this in a
/// loop; a real byte-stream (progress bars via `\r`, TUI escapes) flows through
/// unmodified — there is NO wall-clock timeout, unlike the agent Bash tool.
#[tauri::command]
pub async fn pty_read(
    pid: PtyHandler,
    state: tauri::State<'_, TerminalState>,
) -> Result<tauri::ipc::Response, String> {
    let session = state
        .sessions
        .read()
        .await
        .get(&pid)
        .ok_or("Unavailable pid")?
        .clone();
    // Waiting for output is BLOCKING (an idle shell prompt waits indefinitely), so
    // it runs on a dedicated blocking thread via spawn_blocking: the async workers
    // stay free to schedule pty_write / pty_resize / other commands. The kernel
    // reads themselves happen on the session's own pump thread (pty_pump), which
    // is what lets one call carry a whole burst.
    let output = Arc::clone(&session.output);
    let read_result: Result<Vec<u8>, String> =
        tauri::async_runtime::spawn_blocking(move || output.take(READ_MAX, READ_LINGER))
            .await
            .map_err(|e| e.to_string())?; // JoinError (blocking thread panicked/cancelled)
    let buf = read_result?;
    if buf.is_empty() {
        Err(String::from("EOF"))
    } else {
        Ok(tauri::ipc::Response::new(buf))
    }
}

/// Resize the PTY viewport (columns × rows) — driven by xterm's fit addon.
#[tauri::command]
pub async fn pty_resize(
    pid: PtyHandler,
    cols: u16,
    rows: u16,
    state: tauri::State<'_, TerminalState>,
) -> Result<(), String> {
    let session = state
        .sessions
        .read()
        .await
        .get(&pid)
        .ok_or("Unavailable pid")?
        .clone();
    session
        .master
        .lock()
        .await
        .resize(PtySize {
            rows,
            cols,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| e.to_string())?;
    Ok(())
}

/// Kill the PTY's child process (SIGHUP) and drop the session. Called on tab close
/// and on window close so no orphan shells survive (AC6). The frontend stops polling
/// a killed PTY and never asks for its exit status, so the session is removed HERE
/// (before, it stayed in the registry for the app's lifetime) and the child is
/// reaped off the async runtime, giving up after REAP_WAIT so a child that ignores
/// SIGHUP never pins a thread.
#[tauri::command]
pub async fn pty_kill(
    pid: PtyHandler,
    state: tauri::State<'_, TerminalState>,
) -> Result<(), String> {
    let session = state
        .sessions
        .write()
        .await
        .remove(&pid)
        .ok_or("Unavailable pid")?;
    let killed = session.child_killer.lock().await.kill().map_err(|e| e.to_string());
    tauri::async_runtime::spawn_blocking(move || {
        let deadline = std::time::Instant::now() + REAP_WAIT;
        loop {
            match session.child.blocking_lock().try_wait() {
                Ok(Some(_)) | Err(_) => break,
                Ok(None) if std::time::Instant::now() >= deadline => break,
                Ok(None) => std::thread::sleep(std::time::Duration::from_millis(50)),
            }
        }
        // `session` drops here: master + writer close; the pump thread sees EOF.
    });
    killed
}

/// How long pty_kill waits for a killed child to exit before giving up reaping it.
const REAP_WAIT: std::time::Duration = std::time::Duration::from_secs(3);

/// Wait for the child to exit and return its exit code, then remove the session
/// from the registry (only after the child has actually exited).
#[tauri::command]
pub async fn pty_exitstatus(
    pid: PtyHandler,
    state: tauri::State<'_, TerminalState>,
) -> Result<u32, String> {
    let session = state
        .sessions
        .read()
        .await
        .get(&pid)
        .ok_or("Unavailable pid")?
        .clone();
    let exitstatus = session
        .child
        .lock()
        .await
        .wait()
        .map_err(|e| e.to_string())?
        .exit_code();

    // Remove the session only after the child has exited.
    let _ = state.sessions.write().await.remove(&pid);
    Ok(exitstatus)
}

/// List all live PTY session handles. Used by the window-close reaper to kill
/// every remaining PTY child (AC6 backstop for when the frontend's per-tab
/// cleanup didn't run, e.g. on a hard window close).
#[tauri::command]
pub async fn pty_get_all_pids(
    state: tauri::State<'_, TerminalState>,
) -> Result<Vec<PtyHandler>, String> {
    let sessions = state.sessions.read().await;
    Ok(sessions.keys().copied().collect())
}

/// Kill every live PTY child and clear the registry. Called from the window
/// close handler in lib.rs as the Rust-side backstop to the frontend's
/// beforeunload closeAll (defense-in-depth for orphan reaping).
pub async fn reap_all_ptys(state: &TerminalState) {
    let handlers: Vec<PtyHandler> = {
        let sessions = state.sessions.read().await;
        sessions.keys().copied().collect()
    };
    for h in handlers {
        let session = { state.sessions.read().await.get(&h).cloned() };
        if let Some(session) = session {
            let _ = session.child_killer.lock().await.kill();
        }
    }
    state.sessions.write().await.clear();
}

#[cfg(test)]
mod tests {
    use super::{pick_unix_shell, resolve_default_cwd, terminal_home};

    fn env_of<'a>(pairs: &'a [(&'a str, &'a str)]) -> impl Fn(&str) -> Option<String> + 'a {
        move |k| pairs.iter().find(|(n, _)| *n == k).map(|(_, v)| v.to_string())
    }

    #[test]
    fn windows_home_prefers_userprofile_then_home() {
        let both = [("USERPROFILE", r"C:\Users\a"), ("HOME", "/home/a")];
        assert_eq!(terminal_home(true, env_of(&both)), Some(r"C:\Users\a".to_string()));
        let home_only = [("HOME", "/home/a")];
        assert_eq!(terminal_home(true, env_of(&home_only)), Some("/home/a".to_string()));
        let empty_profile = [("USERPROFILE", ""), ("HOME", "/home/a")];
        assert_eq!(terminal_home(true, env_of(&empty_profile)), Some("/home/a".to_string()));
        assert_eq!(terminal_home(true, env_of(&[])), None);
    }

    #[test]
    fn unix_home_is_home_only() {
        let profile_only = [("USERPROFILE", r"C:\Users\a")];
        assert_eq!(terminal_home(false, env_of(&profile_only)), None);
        let both = [("USERPROFILE", r"C:\Users\a"), ("HOME", "/home/a")];
        assert_eq!(terminal_home(false, env_of(&both)), Some("/home/a".to_string()));
    }

    #[test]
    fn shell_is_existing_dollar_shell_else_bash_else_sh() {
        let linux: &[&str] = &["/bin/bash", "/bin/sh"];
        let all = |_: &str| true;
        assert_eq!(pick_unix_shell(Some("/usr/bin/fish".into()), linux, all), "/usr/bin/fish");
        let only_bash = |p: &str| p == "/bin/bash";
        assert_eq!(pick_unix_shell(Some("/opt/gone/zsh".into()), linux, only_bash), "/bin/bash");
        assert_eq!(pick_unix_shell(None, linux, only_bash), "/bin/bash");
        assert_eq!(pick_unix_shell(Some("  ".into()), linux, all), "/bin/bash");
        let only_sh = |p: &str| p == "/bin/sh";
        assert_eq!(pick_unix_shell(Some("/bin/zsh".into()), linux, only_sh), "/bin/sh");
        assert_eq!(pick_unix_shell(None, linux, |_: &str| false), "/bin/sh");
    }

    #[test]
    fn macos_fallback_prefers_zsh_then_bash() {
        let mac: &[&str] = &["/bin/zsh", "/bin/bash", "/bin/sh"];
        assert_eq!(pick_unix_shell(None, mac, |_: &str| true), "/bin/zsh");
        assert_eq!(pick_unix_shell(None, mac, |p: &str| p != "/bin/zsh"), "/bin/bash");
        assert_eq!(pick_unix_shell(None, &[], |_: &str| false), "/bin/sh");
    }

    /// A Linux machine without $SHELL (a systemd/desktop launch, a container) has
    /// no /bin/zsh as a rule: the fallback starts with bash, never zsh.
    #[cfg(not(target_os = "macos"))]
    #[test]
    fn non_macos_fallback_starts_with_bash() {
        // imported here, not by the module: on macOS no test uses it (an unused import)
        use super::UNIX_FALLBACK_SHELLS;
        assert_eq!(UNIX_FALLBACK_SHELLS, &["/bin/bash", "/bin/sh"]);
        assert_eq!(pick_unix_shell(None, UNIX_FALLBACK_SHELLS, |_: &str| true), "/bin/bash");
    }

    /// lib.rs's login-shell probes (PATH capture, node and python version checks)
    /// take the shell from [`super::user_shell`], not from their own `$SHELL`
    /// read with a hard-coded zsh default (wrong on Linux, where zsh is rarely
    /// installed and the probe then silently fails).
    #[test]
    fn lib_reads_the_shell_only_through_user_shell() {
        let lib = include_str!("lib.rs");
        let needle = ["env::var(", "\"SHELL\")"].concat();
        assert_eq!(lib.matches(needle.as_str()).count(), 0, "lib.rs reads $SHELL itself");
        assert!(!lib.contains(&["\"/bin/", "zsh\""].concat()), "lib.rs hard-codes a zsh path");
        assert!(lib.matches("terminal::user_shell()").count() >= 3);
    }

    /// A real PTY: the child's exit reaches the pump as EOF after all its output
    /// (macOS reports it as EIO, which the pump maps to EOF) — the exited-shell bar
    /// and exit status depend on it.
    #[test]
    fn a_real_pty_reaches_eof_when_the_child_exits() {
        use crate::pty_pump::OutputPump;
        use portable_pty::{native_pty_system, CommandBuilder, PtySize};
        use std::time::{Duration, Instant};
        let pair = native_pty_system()
            .openpty(PtySize { rows: 24, cols: 80, pixel_width: 0, pixel_height: 0 })
            .unwrap();
        let reader = pair.master.try_clone_reader().unwrap();
        let mut cmd = CommandBuilder::new("/bin/sh");
        cmd.args(["-c", "printf hello"]);
        cmd.cwd("/"); // other tests here point HOME at temp dirs that may be gone
        let mut child = pair.slave.spawn_command(cmd).unwrap();
        let portable_pty::PtyPair { master, slave } = pair;
        drop(slave);
        let pump = OutputPump::start(reader);
        let t = Instant::now();
        let mut got = Vec::new();
        loop {
            let chunk = pump.take(1 << 16, Duration::from_millis(4)).unwrap();
            if chunk.is_empty() {
                break;
            }
            got.extend(chunk);
            assert!(t.elapsed() < Duration::from_secs(10), "no EOF after the child exited");
        }
        assert!(String::from_utf8_lossy(&got).contains("hello"));
        child.wait().unwrap();
        drop(master);
    }

    // NOTE: these tests mutate the process-global HOME. `resolve_default_cwd`
    // reads HOME, and cargo runs tests in PARALLEL threads by default, so a
    // shared HOME would race. We serialize the HOME-dependent tests behind a
    // mutex and each restores nothing (they set their own value under the lock).
    use std::sync::Mutex;
    static HOME_LOCK: Mutex<()> = Mutex::new(());

    #[test]
    fn passed_non_empty_cwd_wins() {
        // No HOME dependency — a passed non-empty cwd short-circuits before HOME.
        assert_eq!(
            resolve_default_cwd(Some("/Users/x/Projects/AIDLC".to_string())),
            "/Users/x/Projects/AIDLC"
        );
    }

    #[test]
    fn none_cwd_defaults_to_swarmws_when_it_exists() {
        // AC3: a no-cwd terminal starts in $HOME/.swarm-ai/SwarmWS when that dir
        // EXISTS. Create it under a unique temp HOME so the is_dir() check passes.
        let _g = HOME_LOCK.lock().unwrap();
        let home = std::env::temp_dir().join("swarmws_test_home_exists");
        let ws = home.join(".swarm-ai").join("SwarmWS");
        std::fs::create_dir_all(&ws).unwrap();
        std::env::set_var("HOME", &home);
        assert_eq!(
            resolve_default_cwd(None),
            ws.to_string_lossy().to_string()
        );
        let _ = std::fs::remove_dir_all(&home);
    }

    #[test]
    fn empty_cwd_treated_as_absent() {
        // Empty/whitespace cwd is treated as absent → resolves like None.
        let _g = HOME_LOCK.lock().unwrap();
        let home = std::env::temp_dir().join("swarmws_test_home_empty");
        let ws = home.join(".swarm-ai").join("SwarmWS");
        std::fs::create_dir_all(&ws).unwrap();
        std::env::set_var("HOME", &home);
        let expected = ws.to_string_lossy().to_string();
        assert_eq!(resolve_default_cwd(Some("".to_string())), expected);
        assert_eq!(resolve_default_cwd(Some("   ".to_string())), expected);
        let _ = std::fs::remove_dir_all(&home);
    }

    use super::build_pty_env;
    use std::collections::BTreeMap;

    #[test]
    fn build_pty_env_forces_color_term() {
        // AC1: an empty caller env still yields a color-capable TERM so the shell
        // (and ls/git) enable color → command vs output become distinguishable.
        let _g = HOME_LOCK.lock().unwrap(); // serialize: this test reads/writes LANG env
        let out = build_pty_env(BTreeMap::new());
        assert_eq!(out.get("TERM").map(String::as_str), Some("xterm-256color"));
        assert_eq!(out.get("COLORTERM").map(String::as_str), Some("truecolor"));
        // LANG is set to the UTF-8 default ONLY when neither caller nor the
        // process env has one. Drive the process-env branch deterministically.
        std::env::remove_var("LANG");
        let out_no_lang = build_pty_env(BTreeMap::new());
        assert_eq!(out_no_lang.get("LANG").map(String::as_str), Some("en_US.UTF-8"));
        std::env::set_var("LANG", "de_DE.UTF-8");
        let out_inherited = build_pty_env(BTreeMap::new());
        // inherited process LANG present → we do NOT inject our default (no clobber)
        assert_eq!(out_inherited.get("LANG"), None);
        std::env::remove_var("LANG");
    }

    #[test]
    fn build_pty_env_preserves_caller_lang_but_forces_term() {
        // LANG defers to the caller (don't clobber a user locale); TERM is forced
        // (the emulator is authoritative — a stale inherited TERM must not win).
        let mut input = BTreeMap::new();
        input.insert("LANG".to_string(), "ja_JP.UTF-8".to_string());
        input.insert("TERM".to_string(), "dumb".to_string());
        input.insert("MY_VAR".to_string(), "keep".to_string());
        let out = build_pty_env(input);
        assert_eq!(out.get("LANG").map(String::as_str), Some("ja_JP.UTF-8"));
        assert_eq!(out.get("TERM").map(String::as_str), Some("xterm-256color"));
        assert_eq!(out.get("MY_VAR").map(String::as_str), Some("keep"));
    }

    #[test]
    fn falls_back_to_home_when_swarmws_missing() {
        // Adversarial fix: if $HOME/.swarm-ai/SwarmWS does NOT exist (fresh
        // machine), fall back to $HOME (always present) rather than returning a
        // missing dir that portable-pty's chdir would reject with ENOENT.
        let _g = HOME_LOCK.lock().unwrap();
        let home = std::env::temp_dir().join("swarmws_test_home_missing");
        std::fs::create_dir_all(&home).unwrap();
        // Deliberately do NOT create .swarm-ai/SwarmWS under it.
        let _ = std::fs::remove_dir_all(home.join(".swarm-ai"));
        std::env::set_var("HOME", &home);
        assert_eq!(
            resolve_default_cwd(None),
            home.to_string_lossy().to_string()
        );
        let _ = std::fs::remove_dir_all(&home);
    }
}
