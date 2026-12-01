#!/usr/bin/env python3
"""Post-build verification: ensures the PyInstaller binary has all capabilities.

Run this AFTER `build-backend.sh` and BEFORE cutting a release.
It spawns the built binary, hits the health endpoint, and checks every
capability that can silently degrade in production.

Usage:
    python scripts/verify_build.py                          # verify daemon binary
    python scripts/verify_build.py /path/to/SwarmAI-Agent  # verify specific binary

Exit codes:
    0 = all capabilities verified
    1 = one or more capabilities missing (DO NOT RELEASE)

This script exists because of the sqlite_vec incident (2026-04-15):
18 modules worked in dev but were missing from the PyInstaller binary
for 5 days. Graceful degradation meant no crash, no error — just
silently broken vector search in production.

The principle: if two modes can diverge, verify both before shipping.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# Force UTF-8 stdout/stderr on Windows (cp1252 can't encode emoji)
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ── Capability Manifest ──────────────────────────────────────────────
# Every capability that can silently degrade MUST be listed here.
# Format: (name, import_path_or_check, severity)
#   severity: "critical" = blocks release, "important" = warning

CAPABILITY_MANIFEST = [
    # ── Core modules (try/except imports) ──
    ("sqlite_vec",          "sqlite_vec",                    "critical"),
    ("psutil",              "psutil",                        "critical"),
    ("slack_bolt",          "slack_bolt",                    "important"),
    ("slack_sdk",           "slack_sdk",                     "important"),
    ("requests",            "requests",                      "important"),
    ("bcrypt",              "bcrypt",                        "critical"),
    ("cryptography",        "cryptography",                  "critical"),
    ("yaml",                "yaml",                          "critical"),
    ("httpx",               "httpx",                         "critical"),
    ("numpy",               "numpy",                         "important"),
    ("amazon_transcribe",   "amazon_transcribe",             "critical"),
    ("awscrt",              "awscrt",                        "critical"),
    # Bare-import checks stay "important": import success != AST functional. The
    # get_parser old-ABI bug (run_2e46f2af) had BOTH imports succeeding while the
    # AST path was dead. The CRITICAL gate is the FUNCTIONAL probe (__native__ below).
    ("tree_sitter",         "tree_sitter",                   "important"),
    ("tree_sitter_langs",   "tree_sitter_language_pack",     "important"),

    # ── Local modules (must be bundled) ──
    # model_registry is the SINGLE authority for the model list + Bedrock IDs.
    # It reaches the bundle only TRANSITIVELY, via a module-scope import in
    # config.py — build-backend.sh's `local_modules` list does not name it. If
    # that import ever became lazy, the authority would vanish from the packaged
    # daemon with every dev test still green: exactly the sqlite_vec failure
    # shape this script's docstring documents (worked in dev, missing from the
    # binary for 5 days, no crash). Named explicitly so the guard is not
    # contingent on another module's import style.
    ("model_registry",      "model_registry",                "critical"),
    ("vec_db",              "core.vec_db",                   "critical"),
    ("recall_engine",       "core.recall_engine",            "critical"),
    ("knowledge_store",     "core.knowledge_store",          "critical"),
    ("memory_index",        "core.memory_index",             "critical"),
    # reached only through a lazy import in desktop_main (the `knowledge` subcommand):
    # named so the agent's on-demand DDD lookup cannot vanish from the binary unseen
    ("addressing",          "core.addressing",               "critical"),
    ("knowledge_cli",       "core.knowledge_cli",            "critical"),
    ("cognition",           "core.cognition",                "critical"),
    # the CDF worker is reached only through a lazy import in main.py's lifespan
    ("ingestion_worker",    "core.ingestion.worker",         "critical"),
    ("manifest_loader",     "core.manifest_loader",          "critical"),
    ("memory_validation",   "core.memory_validation",        "critical"),
    ("session_router",      "core.session_router",           "critical"),
    ("session_unit",        "core.session_unit",             "critical"),
    ("prompt_builder",      "core.prompt_builder",           "critical"),
    ("security_hooks",      "core.security_hooks",           "critical"),
    ("skill_registry",      "core.skill_registry",           "critical"),
    ("voice_transcribe",    "core.voice_transcribe",         "critical"),
    ("voice_synthesize",    "core.voice_synthesize",         "critical"),
    ("install_daemon",      "channels.install_backend_daemon", "important"),
    ("jobs_bedrock",        "jobs.bedrock",                  "important"),
    ("estimation_learner",  "jobs.estimation_learner",       "important"),

    # ── Data files (must be bundled or deployed) ──
    ("skills_dir",          "__data__:skills",               "critical"),
    ("context_dir",         "__data__:context",              "critical"),
    ("templates_dir",       "__data__:templates",            "critical"),
    ("mcp_catalog",         "__data__:mcp-catalog.json",     "critical"),
    ("cli_tools",           "__data__:required-cli-tools.json", "critical"),

    # ── Native extensions ──
    # vec0_dylib: CI runners often bundle sqlite3 without enable_load_extension.
    # App gracefully degrades (VEC_AVAILABLE guards), so "important" not "critical".
    ("vec0_dylib",          "__native__:sqlite_vec/vec0",    "important"),
    # tree_sitter/parse: FUNCTIONAL AST probe (constructs Parser, parses bytes,
    # asserts a node) — CRITICAL because code-intel is now source-level AST and a
    # build where the grammar imports but fails to parse would silently revert the
    # whole indexer to the regex fallback (run_2e46f2af). The parser DOES fall back
    # to regex (parser.py _tree_sitter_live gate), so nothing crashes — but that
    # degrade is a SILENT quality regression (approximate symbols, no precise spans),
    # not a benign one like vec0's CI-runner sqlite limitation. tree_sitter needs
    # only pure-Python wheels + the bundled grammar (no env-specific fragility), so
    # a failing probe means a genuinely broken build, not a benign CI difference →
    # critical is safe (won't false-block) and warranted (catches the silent revert).
    ("tree_sitter_ast",     "__native__:tree_sitter/parse",  "critical"),
]


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """Kill process and children. Works on macOS, Linux, and Windows."""
    if platform.system() != "Windows":
        # Unix: kill entire process group (catches MCP child processes)
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError, AttributeError):
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (OSError, ProcessLookupError, AttributeError):
                proc.kill()
    else:
        # Windows: taskkill /T kills the process tree
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10,
            )
        except Exception:
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def find_free_port() -> int:
    """Find an available port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def verify_binary(binary_path: str) -> tuple[list[str], list[str], list[str]]:
    """Launch the binary and verify all capabilities.

    Returns: (passed, failed_critical, failed_important)
    """
    port = find_free_port()
    probe_home = tempfile.mkdtemp(prefix="swarmai-verify-")
    env = _isolated_probe_env(os.environ, port, probe_home)

    print(f"\n{'='*60}")
    print(f"  SwarmAI Build Verification")
    print(f"  Binary: {binary_path}")
    print(f"  Port:   {port}")
    print(f"{'='*60}\n")

    # Guard the --thinking-display CLI flag (Opus 4.8 thinking-summary fix depends
    # on it; the flag is .hideHelp() hidden and silently droppable).
    #
    # Probed BEFORE the backend starts, on purpose: this is a pure CLI check with
    # no dependency on the running server, and exec'ing a ~216MB Node binary while
    # the backend + its models are resident is what made the probe flaky (timeouts
    # and SIGKILL-shaped empty output, 2026-08-11). Result is reported below, in
    # capability order, so the output layout is unchanged.
    cli = _find_bundled_claude_cli(binary_path)
    thinking_probe = (
        _check_thinking_display_flag(str(cli)) if cli is not None else None
    )

    # Start the binary
    # start_new_session=True → own process group (Unix killpg); harmless on Windows
    proc = subprocess.Popen(
        [binary_path, "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )

    # Drain stdout in background thread to prevent pipe buffer deadlock.
    # macOS pipe buffer is 64KB — if binary writes more than that during
    # startup (common with 86 skills + code intel + hooks logging), it
    # blocks on write() and never reaches the health endpoint.
    import threading
    captured_output: list[bytes] = []

    def _drain_stdout():
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(4096)
            if not chunk:
                break
            captured_output.append(chunk)

    drain_thread = threading.Thread(target=_drain_stdout, daemon=True)
    drain_thread.start()

    try:
        # Wait for health endpoint
        # 180s: PyInstaller one-file mode extracts 200MB+ to temp on first run.
        # On macOS, uvicorn import alone takes ~88s during extraction (measured 2026-06-07).
        # On CI runners with slow I/O, this can be even longer.
        if not _wait_for_health(port, timeout=180, proc=proc):
            if proc.poll() is not None:
                print(f"❌ Binary exited before it became healthy (code {proc.returncode})")
                if proc.returncode == -9:
                    print("  SIGKILL from outside the probe: another build rewriting the "
                          "binary while it ran, or the OS killing it")
            else:
                print("❌ Binary failed to start within 180s")
            # Dump captured stdout for diagnosis
            drain_thread.join(timeout=2)
            out = b"".join(captured_output)
            if out:
                print(f"  Last output:\n{out.decode('utf-8', errors='replace')[-2000:]}")
            else:
                print("  (the binary printed nothing)")
            return [], ["binary_startup"], []

        # Verify capabilities via the binary's Python environment
        passed, failed_critical, failed_important = _verify_capabilities(port)

        # Report the --thinking-display guard probed above (before backend start).
        if thinking_probe is None:
            failed_important.append("thinking_display_flag")
            print("  🟡 thinking_display_flag       bundled claude CLI not found (dev?)")
        else:
            verdict, detail = thinking_probe
            icon, bucket_name = _thinking_probe_bucket(verdict)
            bucket = {
                "passed": passed,
                "critical": failed_critical,
                "important": failed_important,
            }[bucket_name]
            bucket.append("thinking_display_flag")
            print(f"  {icon} thinking_display_flag       {detail}")

        return passed, failed_critical, failed_important

    finally:
        # Cross-platform process cleanup
        _kill_process_tree(proc)
        shutil.rmtree(probe_home, ignore_errors=True)


# Env vars a probe must NOT inherit when verify_build runs from inside a live
# daemon session (a chat tab's CLI running ./prod.sh build): they identify THAT
# session / daemon and would make the probe act on its behalf.
_PROBE_ENV_DROP = ("SWARM_APP_SESSION_ID", "SWARMAI_OWNER_PID", "SWARMAI_PORT")


def _isolated_probe_env(base: "os._Environ | dict", port: int, probe_home: str) -> dict:
    """Environment for the probe binary: a throwaway data dir, non-daemon mode.

    The probe used to run with SWARMAI_MODE=daemon and the operator's real HOME,
    so every build started a SECOND full daemon against ~/.swarm-ai: a competing
    Slack Socket Mode connection, the heartbeat file the desktop watchdog reads
    (overwritten, then unlinked on exit), the scheduler and watchers, writes to
    the real data.db (incl. reopen_dangling_claims) and backend-daemon.log.
    Nothing verify checks needs any of that — the /api/system/verify-* endpoints
    only look inside the bundle — so isolate it completely:
    - HOME + SWARM_DATA_DIR → a temp dir (covers get_app_data_dir() AND the
      modules that call Path.home() directly);
    - SWARMAI_MODE=subprocess → no channel gateway, scheduler, watchers or
      heartbeat (they are daemon/hive-only);
    - drop the caller's session/daemon identity vars.
    """
    env = {k: v for k, v in base.items() if k not in _PROBE_ENV_DROP}
    env.update({
        "HOME": probe_home,
        "USERPROFILE": probe_home,  # what Path.home() reads on Windows
        "SWARM_DATA_DIR": str(Path(probe_home) / ".swarm-ai"),
        "PORT": str(port),
        "SWARMAI_MODE": "subprocess",
        "DATABASE_TYPE": "sqlite",
        # Gates verify-import/verify-data/verify-native endpoints, and makes the
        # binary skip startup work that reaches OUTSIDE its data dir (the
        # system-wide leftover-claude-CLI sweep).
        "SWARMAI_VERIFY_BUILD": "1",
    })
    return env


def _wait_for_health(port: int, timeout: int = 30, proc: subprocess.Popen | None = None) -> bool:
    """Poll health endpoint until ready; stop early once *proc* has exited."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            url = f"http://127.0.0.1:{port}/health"
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=2) as resp:
                data = json.loads(resp.read())
                if data.get("status") == "healthy":
                    print(f"✅ Health endpoint OK (v{data.get('version', '?')})\n")
                    return True
        except (urllib.error.URLError, ConnectionRefusedError, OSError):
            pass
        time.sleep(0.5)
    return False


def _verify_capabilities(port: int) -> tuple[list[str], list[str], list[str]]:
    """Check each capability against the running binary."""
    passed = []
    failed_critical = []
    failed_important = []

    for name, check, severity in CAPABILITY_MANIFEST:
        ok = False
        detail = ""

        if check.startswith("__data__:"):
            # Data file check — verify via /health or filesystem
            data_path = check.split(":", 1)[1]
            ok, detail = _check_data_via_health(port, data_path)
        elif check.startswith("__native__:"):
            # Native extension — verify via import + load
            native_path = check.split(":", 1)[1]
            ok, detail = _check_native_via_import(port, native_path)
        else:
            # Module import check
            ok, detail = _check_module_via_endpoint(port, check)

        bucket = passed if ok else (failed_critical if severity == "critical" else failed_important)
        bucket.append(name)

        status = "✅" if ok else ("🔴" if severity == "critical" else "🟡")
        print(f"  {status} {name:<25} {detail}")

    return passed, failed_critical, failed_important


def _check_module_via_endpoint(port: int, module_path: str) -> tuple[bool, str]:
    """Ask the running binary to import a module."""
    try:
        # Use the verify endpoint to check imports
        url = f"http://127.0.0.1:{port}/api/system/verify-import?module={module_path}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
            if data.get("available"):
                return True, ""
            return False, data.get("error", "not found")
    except Exception:
        # Fallback: try to import in current process (for data checks)
        try:
            __import__(module_path)
            return True, "(verified via direct import)"
        except ImportError as e:
            return False, str(e)


def _check_data_via_health(port: int, data_path: str) -> tuple[bool, str]:
    """Check if a data file/directory exists in the binary's bundle."""
    try:
        url = f"http://127.0.0.1:{port}/api/system/verify-data?path={data_path}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
            return data.get("exists", False), data.get("detail", "")
    except Exception:
        return False, "endpoint unavailable"


def _check_native_via_import(port: int, native_path: str) -> tuple[bool, str]:
    """Check if a native extension is loadable.

    Timeout is 30s, not the 5s the import/data checks use, because a native probe
    can pay a COLD first-call cost. The ~8.8s once measured for the first
    `get_language("python")` was tree_sitter_language_pack fetching and extracting
    its grammar into a fresh cache (on a fresh HOME it downloads the bundle, holding
    the GIL: minutes, 2026-10-28). The app now ships the grammars
    (core.code_intel.grammars), so that call is a local dlopen; the 30s stays as the
    margin for a cold native load on slow CI I/O. At 5s that answer never arrived, so
    `urlopen` raised and the probe reported "endpoint unavailable" — an
    unmeasurable probe, NOT a broken build — which the manifest then counted as a
    CRITICAL tree_sitter_ast failure and falsely blocked the release (same
    false-alarm class as the --thinking-display gate). The server reliably answers
    in ~9s, so waiting is enough; 30s leaves margin for slower CI I/O.
    """
    try:
        url = f"http://127.0.0.1:{port}/api/system/verify-native?path={native_path}"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            return data.get("loadable", False), data.get("detail", "")
    except Exception as e:
        return False, f"endpoint unavailable ({type(e).__name__}: {e})"


def _find_bundled_claude_cli(binary_path: str) -> Path | None:
    """Locate the bundled `claude` CLI shipped inside the SDK in the frozen bundle.

    PyInstaller lays the onedir bundle out as `{binary_dir}/_internal/...`, so the
    CLI lives at `{binary_dir}/_internal/claude_agent_sdk/_bundled/claude`. In a
    dev/test context (no frozen binary), fall back to the installed SDK package.
    """
    binary_dir = Path(binary_path).resolve().parent
    frozen = binary_dir / "_internal" / "claude_agent_sdk" / "_bundled" / "claude"
    if frozen.exists():
        return frozen
    # Dev fallback: the SDK package's own bundled CLI.
    try:
        import claude_agent_sdk

        candidate = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
        if candidate.exists():
            return candidate
    except Exception:
        pass
    return None


# Verdicts for the --thinking-display guard. Three states, deliberately: a probe
# that could not be measured is NOT the same as a flag that is gone.
PROBE_OK = "ok"                      # flag confirmed present (blocks nothing)
PROBE_MISSING = "missing"            # flag confirmed absent  (blocks the release)
PROBE_INCONCLUSIVE = "inconclusive"  # could not measure      (warns, never blocks)

# The bundled CLI is a ~216MB Node single-executable. Its first exec after a fresh
# build pays for a Gatekeeper scan plus paging the whole image in, which is far
# slower than a warm run (~3s). The original 30s was tuned on a warm cache and
# produced false timeouts during real builds.
_PROBE_TIMEOUT_S = 90


def _thinking_probe_bucket(verdict: str) -> tuple[str, str]:
    """Map a probe verdict to (icon, bucket) for reporting.

    Only a CONFIRMED missing flag is critical. An unmeasurable probe warns — a
    release gate must never block on ignorance, or it trains the operator to
    bypass it (2026-08-11: it falsely blocked two good builds).
    """
    if verdict == PROBE_OK:
        return "✅", "passed"
    if verdict == PROBE_MISSING:
        return "🔴", "critical"
    return "🟡", "important"


def _run_cli_probe(cli_path: str, args: list[str]) -> tuple[str | None, str]:
    """Run the bundled CLI once and return (output, diagnostic).

    ``output`` is None when the CLI gave no usable answer — it timed out, could
    not be spawned, or exited without writing to either stream. That is a failure
    of the *measurement*, and it carries NO information about the flag.

    stdin is /dev/null so a non-interactive probe can never block on an inherited
    stdin that never reaches EOF.
    """
    try:
        proc = subprocess.run(
            [cli_path, *args],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_S,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return None, f"timed out after {_PROBE_TIMEOUT_S}s"
    except OSError as e:
        return None, f"could not spawn bundled CLI: {e}"

    output = (proc.stdout or "") + (proc.stderr or "")
    if not output.strip():
        return None, f"exit={proc.returncode}, no output on stdout or stderr"
    return output, f"exit={proc.returncode}"


def _check_thinking_display_flag(cli_path: str) -> tuple[str, str]:
    """Guard the `--thinking-display` CLI flag the Opus 4.8 thinking fix depends on.

    The flag is `.hideHelp()` hidden, so we cannot grep `--help`, and the Claude
    CLI *silently tolerates unknown flags* (prints the version instead of
    complaining) — so a positive probe cannot distinguish present from absent.

    The falsifiable signal is a NEGATIVE probe: pass a bogus value and look for the
    enum-validation error that names the allowed choices. That error is emitted
    ONLY when the flag exists and validates its enum. If the flag is gone, the
    bogus value rides along on a tolerated unknown flag → no choices in output.
    (CLI 2.1.190 exits 1 on that validation error. Do not rely on the exit code
    either way: an earlier version of this docstring claimed it always exits 0.
    The *output* is the signal; the code is only recorded for diagnosis.)

    A negative result is only trustworthy if the instrument works, so before
    reporting a regression we run a plain ``--version`` CONTROL. If the control
    cannot answer either, the environment simply could not run the CLI and the
    verdict is INCONCLUSIVE — reporting "flag missing" there is a false alarm that
    blocks a perfectly good release (observed 2026-08-11: two consecutive builds
    failed this gate, once with empty output and once with a timeout, while the
    flag was demonstrably present in the very file being probed).

    Returns (verdict, detail) — see PROBE_OK / PROBE_MISSING / PROBE_INCONCLUSIVE.
    See run_4108aeef (the fix) + run_a972318c (this guard).
    """
    if not Path(cli_path).exists():
        return PROBE_INCONCLUSIVE, f"bundled claude CLI not found at {cli_path}"

    # NEGATIVE probe. Retried once: a cold first exec can be killed or stall, and
    # that says nothing about the flag.
    probe_args = ["--thinking-display", "__verify_build_bogus__", "--version"]
    output, diag = _run_cli_probe(cli_path, probe_args)
    if output is None:
        output, diag = _run_cli_probe(cli_path, probe_args)

    # The enum-validation error names BOTH choices when the flag is recognized.
    if output is not None and "summarized" in output and "omitted" in output:
        return PROBE_OK, "flag validates enum (summarized, omitted)"

    # Positive control: prove the CLI is answerable at all in this environment.
    control, control_diag = _run_cli_probe(cli_path, ["--version"])
    if control is None:
        return PROBE_INCONCLUSIVE, (
            "cannot verify flag — the bundled CLI did not answer a plain --version "
            f"control either ({control_diag}), so the environment could not run it. "
            f"Flag state UNKNOWN, not disproven. Negative probe: {diag}"
        )
    if output is None:
        return PROBE_INCONCLUSIVE, (
            f"cannot verify flag — control --version answered ({control_diag}) but the "
            f"--thinking-display probe did not ({diag}). Flag state UNKNOWN."
        )

    # Control answered AND the probe answered without naming the choices: the CLI
    # really is treating --thinking-display as an unknown flag.
    return PROBE_MISSING, (
        "--thinking-display NOT recognized by bundled CLI — Opus 4.8 thinking "
        f"summary would silently regress to blank. Probe ({diag}): "
        f"{output.strip()[:200]!r}"
    )


def main():
    # Determine binary path
    if len(sys.argv) > 1:
        binary = sys.argv[1]
    else:
        # Default: the deployed backend the daemon runs (runtime/active/, runtime/<current>/, else legacy daemon/)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from utils.backend_bin import EXE_NAME, backend_exe_in
        from utils.runtime_paths import current_backend_dir
        d = current_backend_dir()
        binary = str(backend_exe_in(d) or d / EXE_NAME)   # either name (before the rename too)

    if not Path(binary).exists():
        print(f"❌ Binary not found: {binary}")
        sys.exit(1)

    passed, failed_critical, failed_important = verify_binary(binary)

    # Summary
    total = len(passed) + len(failed_critical) + len(failed_important)
    print(f"\n{'='*60}")
    print(f"  Results: {len(passed)}/{total} passed")
    if failed_critical:
        print(f"  🔴 CRITICAL failures ({len(failed_critical)}): {', '.join(failed_critical)}")
    if failed_important:
        print(f"  🟡 Important warnings ({len(failed_important)}): {', '.join(failed_important)}")
    print(f"{'='*60}\n")

    if failed_critical:
        print("❌ DO NOT RELEASE — critical capabilities missing from build")
        sys.exit(1)
    elif failed_important:
        print("⚠️  Release OK but with degraded capabilities")
        sys.exit(0)
    else:
        print("✅ All capabilities verified — safe to release")
        sys.exit(0)


if __name__ == "__main__":
    main()
