"""Claude SDK environment configuration and client wrapper.

This module isolates environment setup concerns.  It is responsible for:

- ``_configure_claude_environment``    — Reads non-secret app settings from
                                         the in-memory ``AppConfigManager``
                                         cache (zero IO) and sets the minimal
                                         process-level environment variables
                                         consumed by the Claude Agent SDK.
                                         Never sets AWS credential env vars.
- ``_ClaudeClientWrapper``             — Async context-manager wrapper around
                                         ``ClaudeSDKClient`` that suppresses
                                         anyio cancel-scope cleanup errors when
                                         the client is used across asyncio tasks.
- ``_env_lock``                        — Module-level ``asyncio.Lock`` that
                                         serializes ``_configure_claude_environment``
                                         + client creation to prevent concurrent
                                         sessions from racing on ``os.environ``.
"""
from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import os
import logging
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from claude_agent_sdk import (
    ClaudeSDKClient,
    ClaudeAgentOptions,
)

if TYPE_CHECKING:
    from core.app_config_manager import AppConfigManager

logger = logging.getLogger(__name__)

# Module-level lock that serializes _configure_claude_environment + client
# creation.  The Claude Agent SDK reads os.environ at subprocess spawn time,
# so we must hold this lock from env configuration through client.__aenter__()
# to prevent concurrent sessions from seeing each other's env mutations.
_env_lock = asyncio.Lock()

# Tracks the exact AWS_BEARER_TOKEN_BEDROCK value WE injected into the long-lived
# daemon's os.environ (bedrock_api_key mode). Cleanup is keyed on THIS marker, not
# on the currently-persisted token — so a token we injected is always cleared when
# switching away, even if the persisted secret has since been dropped from cache
# (reload/reset/restore). This is the "only pop what WE set" guard that also can't
# clobber a user's own ambient AWS_BEARER_TOKEN_BEDROCK export (that value is never
# recorded here, so it's never popped). None = we have not injected one.
_injected_bearer_token: str | None = None


#: Bytes of system prompt that may ride the CLI's command line. Linux refuses one argument
#: of 128 KiB or more, Windows a whole command line of 32,767 characters, and then the CLI
#: does not start at all; a longer prompt goes to it in a file.
MAX_PROMPT_ARG_BYTES = 16_000 if os.name == "nt" else 120_000


#: Such a file is removed as soon as the CLI has started; one a killed backend left behind goes
#: when the next is written. No start takes this long.
_PROMPT_FILE_STALE_S = 3600


def _prompt_as_file(options: ClaudeAgentOptions) -> tuple[ClaudeAgentOptions, Path | None]:
    """*options* as they are, or, with a system prompt too long for a command line, a copy
    that names a file holding it (only this user can read it) and that file."""
    prompt = options.system_prompt
    if not isinstance(prompt, str):
        return options, None
    data = prompt.encode("utf-8", "replace")
    if len(data) <= MAX_PROMPT_ARG_BYTES:
        return options, None
    from config import get_app_data_dir
    folder = get_app_data_dir() / "run" / "prompts"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("prompt-*"):
        with contextlib.suppress(OSError):
            if time.time() - old.stat().st_mtime > _PROMPT_FILE_STALE_S:
                old.unlink()
    fd, name = tempfile.mkstemp(prefix="prompt-", suffix=".txt", dir=folder)      # 0600
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except BaseException:
        _drop(path)
        raise
    return dataclasses.replace(options, system_prompt={"type": "file", "path": name}), path


def _drop(prompt_file: Path | None) -> None:
    if prompt_file is not None:
        prompt_file.unlink(missing_ok=True)


def _drop_written(writing: asyncio.Future) -> None:
    """The start was cancelled while its prompt was written: the thread goes on, so its file
    is removed when it is there."""
    if not writing.cancelled() and writing.exception() is None:
        _drop(writing.result()[1])


class _ClaudeClientWrapper:
    """Wrapper to handle anyio cleanup errors when ClaudeSDKClient is used with asyncio tasks.

    When receive_response() is called from a different asyncio task than the one that
    created the client, anyio's cancel scope can get confused during cleanup.
    This wrapper suppresses that specific error.
    """

    def __init__(self, options: ClaudeAgentOptions) -> None:
        self.options: ClaudeAgentOptions = options
        self.client: ClaudeSDKClient | None = None
        self.pid: int | None = None  # Captured immediately after subprocess spawn

    async def __aenter__(self) -> ClaudeSDKClient:
        writing = asyncio.ensure_future(asyncio.to_thread(_prompt_as_file, self.options))
        try:
            options, prompt_file = await asyncio.shield(writing)
        except asyncio.CancelledError:
            writing.add_done_callback(_drop_written)
            raise
        try:
            self.client = ClaudeSDKClient(options=options)
            result = await self.client.__aenter__()  # type: ignore[union-attr]
        finally:
            _drop(prompt_file)      # the CLI read it before it answered the handshake
        # Capture PID immediately — this is the most reliable time to extract it.
        # The subprocess is freshly spawned, all internal references are intact.
        self.pid = self._extract_pid()
        if self.pid:
            logger.info("Claude CLI subprocess spawned with pid=%d", self.pid)
        else:
            logger.warning("Could not extract PID from Claude CLI subprocess")
        return result

    def _extract_pid(self) -> int | None:
        """Best-effort PID extraction from the SDK client internal chain.

        Tries multiple paths through the SDK internals since the internal
        structure may vary across SDK versions:
        1. client -> _transport -> _process -> pid (v0.2.x primary path)
        2. client -> _query -> transport -> _process -> pid (v0.2.x query.transport is public)
        3. client -> _process -> pid (direct, future-proofing)
        4. Walk all attributes (last resort)

        Returns None if all paths fail.
        """
        try:
            if self.client is None:
                return None

            # Path 1: client -> _transport -> _process -> pid
            # Primary path for SDK v0.2.x: client stores transport directly
            transport = getattr(self.client, "_transport", None)
            if transport is not None:
                process = getattr(transport, "_process", None)
                if process is not None:
                    pid = getattr(process, "pid", None)
                    if pid is not None:
                        return pid

            # Path 2: client -> _query -> transport -> _process -> pid
            # SDK v0.2.x: Query uses public 'transport' attribute (not '_transport')
            query = getattr(self.client, "_query", None)
            if query is not None:
                transport = getattr(query, "transport", None)
                if transport is not None:
                    process = getattr(transport, "_process", None)
                    if process is not None:
                        pid = getattr(process, "pid", None)
                        if pid is not None:
                            return pid

            # Path 3: client -> _process -> pid (direct)
            process = getattr(self.client, "_process", None)
            if process is not None:
                pid = getattr(process, "pid", None)
                if pid is not None:
                    return pid

            # Path 4: Walk all attributes looking for a process-like object with pid
            for attr_name in dir(self.client):
                if attr_name.startswith("__"):
                    continue
                try:
                    attr = getattr(self.client, attr_name, None)
                    if attr is None:
                        continue
                    # Check if it has a _process or process attribute with pid
                    for proc_attr in ("_process", "process"):
                        proc = getattr(attr, proc_attr, None)
                        if proc is not None:
                            pid = getattr(proc, "pid", None)
                            if isinstance(pid, int) and pid > 0:
                                logger.info(
                                    "PID extracted via fallback path: client.%s.%s.pid = %d",
                                    attr_name, proc_attr, pid,
                                )
                                return pid
                except Exception:
                    continue

            return None
        except Exception as exc:  # noqa: BLE001
            # Degrade-OBSERVABLE. None reads as "no PID found", a legitimate answer, so
            # a parse regression looks exactly like a process that is not running.
            logger.debug("PID extraction failed: %s", exc)
            return None

    async def __aexit__(self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: object) -> bool:
        if self.client is None:
            return False
        try:
            return await self.client.__aexit__(exc_type, exc_val, exc_tb)
        except RuntimeError as e:
            if "cancel scope" in str(e).lower():
                logger.warning(f"Suppressed anyio cleanup error (expected when using asyncio tasks): {e}")
                return False  # Don't suppress the original exception if any
            raise


def _configure_claude_environment(config: AppConfigManager) -> None:
    """Configure env vars for Claude SDK from in-memory config cache.

    Reads non-secret settings from the ``AppConfigManager`` in-memory cache
    (zero IO) and sets the minimal process-level environment variables
    consumed by the Claude Agent SDK.

    **Env vars set by this function:**

    - ``CLAUDE_CODE_USE_BEDROCK`` — always ``"true"``: chat runs on Bedrock (Anthropic-direct
      keys are no longer supported, design 2026-11-01-settings-account-merge §3)
    - ``AWS_REGION`` / ``AWS_DEFAULT_REGION`` — the main region (``aws_account.region``)
    - ``ANTHROPIC_BASE_URL`` — removed: it is the Anthropic-API endpoint, and chat runs on Bedrock
    - ``CLAUDE_CODE_DISABLE_AUTO_MEMORY`` — always ``"1"``; SwarmAI owns its
      memory pipeline (DailyActivity → distillation → MEMORY.md)
    - ``ENABLE_PROMPT_CACHING_1H_BEDROCK`` / ``ENABLE_PROMPT_CACHING_1H`` — ``"1"``
      unless already set: prompt-cache writes go to the one-hour tier
    - ``ANTHROPIC_API_KEY`` — never injected
    - ``AWS_BEARER_TOKEN_BEDROCK`` — injected in Bedrock API-key
      (``auth_method=="bedrock_api_key"``) mode from the persisted secret;
      cleared for other Bedrock methods if WE injected it

    **Env vars NOT set** (delegated to AWS credential chain):

    - ``AWS_ACCESS_KEY_ID``, ``AWS_SECRET_ACCESS_KEY``, ``AWS_SESSION_TOKEN``

    """
    # 1. Bedrock + region (from cached config, zero IO). An old use_bedrock=false
    # (Anthropic direct) is ignored here; aws_account.retire_anthropic_direct rewrites it.
    os.environ["CLAUDE_CODE_USE_BEDROCK"] = "true"
    # The one reader of the main region (aws_account.region): the model id's profile
    # geography is derived from the same value (config.get_bedrock_model_id), so the
    # region the CLI calls from and the id it calls can never disagree.
    try:
        from core import aws_account
        region = aws_account.region(config)
    except Exception as exc:  # noqa: BLE001 — a config object region() cannot read
        logger.warning("main region unreadable (%s); using aws_region as stored", exc)
        region = config.get("aws_region", "us-east-1") or "us-east-1"
    os.environ["AWS_REGION"] = region
    os.environ["AWS_DEFAULT_REGION"] = region
    # Bedrock API-key (bearer-token) mode — inject the persisted
    # AWS_BEARER_TOKEN_BEDROCK so the CLI subprocess authenticates to
    # bedrock-runtime with the bearer token instead of the sigv4 credential
    # chain (verified: the CLI reads this env var; botocore does too). Only
    # active when auth_method=="bedrock_api_key" with a real token; all other
    # Bedrock methods (ada/sso/iam_role) must NOT carry it.
    #
    # Cleanup is keyed on `_injected_bearer_token` (what WE set), NOT on the
    # currently-persisted value — so a token we injected is ALWAYS cleared when
    # switching away, even if the persisted secret vanished from cache
    # (reload/reset/restore) while this long-lived daemon kept running. A stale
    # injected token would otherwise be preferred by botocore/CLI over sigv4 and
    # silently hijack an ada/sso spawn (Gate-2 correctness finding). We never
    # record a user's own ambient export here, so we never clobber it.
    global _injected_bearer_token
    _bearer = config.get("aws_bearer_token_bedrock")
    if config.get("auth_method") == "bedrock_api_key" and _bearer:
        os.environ["AWS_BEARER_TOKEN_BEDROCK"] = _bearer
        _injected_bearer_token = _bearer
    elif _injected_bearer_token is not None and \
            os.environ.get("AWS_BEARER_TOKEN_BEDROCK") == _injected_bearer_token:
        os.environ.pop("AWS_BEARER_TOKEN_BEDROCK", None)
        _injected_bearer_token = None

    # 2. No Anthropic-API endpoint: chat runs on Bedrock
    os.environ.pop("ANTHROPIC_BASE_URL", None)

    # 3. Disable CLI auto-memory — SwarmAI owns its own memory pipeline
    # (DailyActivity → distillation → MEMORY.md). CLI auto-memory would
    # create conflicting writes and duplicate context injection.
    os.environ["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"

    # 3b. Prompt cache on the one-hour tier. The CLI writes the five-minute tier by
    # default, so a turn after a normal pause (reading the answer, a meeting) re-writes
    # the whole cached prefix — a few hundred thousand tokens in a long session — and
    # its first token waits for that prefill. The one-hour tier costs more per written
    # token (2x base input vs 1.25x) but a pause under an hour reads the prefix instead
    # of re-writing it. The CLI reads ENABLE_PROMPT_CACHING_1H_BEDROCK on Bedrock and
    # ENABLE_PROMPT_CACHING_1H otherwise; both are set so a mode switch needs nothing.
    # setdefault: an explicit export (e.g. "0") wins.
    os.environ.setdefault("ENABLE_PROMPT_CACHING_1H_BEDROCK", "1")
    os.environ.setdefault("ENABLE_PROMPT_CACHING_1H", "1")

    # 4. Ownership tag — all child processes inherit this so the orphan
    # reaper can identify which backend instance spawned them.  This is
    # the foundation of the ownership-based orphan detection model:
    # only processes with this tag AND a dead owner are killed.
    os.environ["SWARMAI_OWNER_PID"] = str(os.getpid())
    # the same owner with its start time (core/owner_id): a reader tells a dead owner whose
    # pid another process took from a live one (session_utils.read_owner)
    from core import owner_id
    os.environ["SWARMAI_OWNER"] = owner_id.token()
    logger.info("Ownership tag set: SWARMAI_OWNER_PID=%d SWARMAI_OWNER=%s", os.getpid(),
                os.environ["SWARMAI_OWNER"])

    # 5. SDK initialize timeout — controls how long the SDK waits for the
    # CLI subprocess to complete its `initialize` control handshake (MCP
    # server startup, plugin sync, etc.).  Default is 60s which is too
    # tight for cross-region Bedrock (Beijing → us-east-1) + 5 MCP servers.
    # The SDK reads this env var in milliseconds, floors at 60s:
    #   initialize_timeout = max(CLAUDE_CODE_STREAM_CLOSE_TIMEOUT / 1000, 60)
    # Set to 180s to match our session_unit.INIT_TIMEOUT.
    os.environ.setdefault("CLAUDE_CODE_STREAM_CLOSE_TIMEOUT", "180000")

    # 6. MCP connection mode — PINNED to blocking ("0") deliberately.
    #
    # Read the CLI before changing this. Verified against the actual CLI bundle
    # (claude-code 2.1.145, run_2f19c4e1) — the connect path computes:
    #
    #   O = lK(env.MCP_CONNECTION_NONBLOCKING)          # "0"/"false"/"no"/"off"
    #         ? false                                    #   → BLOCKING
    #         : xH(env.MCP_CONNECTION_NONBLOCKING)       # "1"/"true"/"yes"/"on"
    #           || (opts.nonBlocking ?? false)           #   → else caller opt, default FALSE
    #
    # with lK(undefined) === false and xH(undefined) === false. So:
    #   env "0"   → BLOCKING
    #   env UNSET → BLOCKING   (falls through to opts.nonBlocking ?? false)
    #   env "1"   → non-blocking
    #
    # `opts.nonBlocking` is a CLI-caller option the Python SDK NEVER sets (no
    # occurrence in claude_agent_sdk), so UNSET and "0" are behaviourally
    # IDENTICAL today. Setting "0" is therefore not a cost — it PINS the
    # guarantee so a future SDK/CLI that starts passing nonBlocking=true cannot
    # silently flip us to background init (see the unanswered question below).
    #
    # CORRECTION (run_2f19c4e1) — the removal in run_a7b35b68 was reverted here
    # because BOTH halves of its justification were factually wrong:
    #   1. "Removing this enables background init." FALSE — unset is blocking
    #      (above). The removal was a provable NO-OP: the non-blocking branch was
    #      never taken, and the CLI's own `[MCP] … running fully async` marker
    #      appears in zero log lines across all daemon logs on this machine.
    #   2. "Each of 4 MCPs blocks spawn up to 5s (~20s total)." FALSE — the
    #      blocking wait is ONE batch-level `Promise.race` against a single
    #      deadline constant (1000ms in this CLI build), after which the CLI
    #      abandons the wait and proceeds with connect continuing in background.
    #      Blocking mode's ceiling is ~1s for the whole batch, not ~20s — so it
    #      was never a plausible cause of the measured p50 15.4s / p90 26.3s
    #      spawn. That latency is the CLI startup + SDK `initialize` handshake;
    #      it needs its own root-cause, and MCP mode is not the lever.
    #      (Servers marked alwaysLoad are awaited unconditionally regardless of
    #      this flag — we set alwaysLoad on none of ours, so all are in the
    #      flag-governed batch.)
    #
    # UNANSWERED — resolve before ever setting "1": _check_mcp_health treating
    # "pending" as non-failed only means the health check does not FALSE-ALARM.
    # It says nothing about whether a first-turn tool call against a not-yet-
    # connected MCP succeeds. "Health does not false-alarm" ≠ "the tool works".
    # Blocking mode is what currently makes that question moot.
    os.environ.setdefault("MCP_CONNECTION_NONBLOCKING", "0")

    # 7. AWS credentials are NOT checked here — the SDK resolves them via the standard
    # credential chain at query time; session_unit's pre-flight and retry logic handle
    # an expiry.

    logger.info("Claude environment configured - Bedrock")
