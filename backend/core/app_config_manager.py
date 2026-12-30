"""In-memory cached application configuration backed by SwarmWS/config.json.

Single source of truth for non-secret application settings (Bedrock toggle,
AWS region, model selection, available models, model mapping, base URL,
sandbox settings).

Key design decisions:

- **Single source of truth**: ``SwarmWS/config.json`` is the ONLY place config
  lives.  No DB storage, no env var defaults, no migration from other sources.
- **Zero IO on reads**: The config file is loaded into an in-memory dict at
  startup.  All ``get()`` calls return from the cache.
- **Secret filtering on writes**: ``update()`` strips AWS credentials, API keys,
  and bearer tokens before persisting to disk.
- **Preserve, never destroy**: A missing config file is created from
  ``DEFAULT_CONFIG``. A present-but-unreadable one (empty, invalid JSON, not a
  dict) — and likewise an unparseable ``secrets.json`` — is renamed to
  ``<name>.corrupt-<ts>`` and surfaced via the recovery marker BEFORE anything
  replaces it; if it cannot be preserved it is left untouched (STEERING #20).
- **Atomic writes**: config.json and secrets.json are written via a temp file
  + ``os.replace`` so a crash can never leave a truncated file.
- **New models reach upgraded installs**: a model added to ``model_registry`` is
  appended to a stored ``available_models`` once (``offer_new_registry_models``),
  so it shows in the Settings picker after an upgrade; a model the person
  removed is not added back.
- **Legacy migration**: On first load, if the new path doesn't exist but the
  legacy ``~/.swarm-ai/config.json`` does, the file is moved automatically.
- **File permissions**: The config file is created with ``0o600`` (owner
  read/write only) for privacy.

Public API:

- ``AppConfigManager``  — Main class with ``load()``, ``get()`` and ``update()``.
- ``DEFAULT_CONFIG``     — Dict of default configuration values.
- ``SECRET_KEYS``        — Frozenset of keys that must never be persisted.
"""

import json
import logging
import os
import stat
from pathlib import Path
from typing import Any

from config import get_app_data_dir, get_swarmws
from model_registry import (
    DEFAULT_JUDGE_MODEL,
    FLAGSHIP_MODEL,
    MODEL_NAMES,
    default_available_models,
    default_bedrock_model_map,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SECRET_KEYS: frozenset[str] = frozenset({
    "aws_access_key_id",
    "aws_secret_access_key",
    "aws_session_token",
    "aws_bearer_token",
    # The Bedrock bearer token (AWS_BEARER_TOKEN_BEDROCK). A DEDICATED key —
    # NOT the vague orphan `aws_bearer_token` above — so it maps 1:1 to the
    # botocore-derived env var name and can't be confused with any other
    # AWS bearer token. Persisted to the durable 0o600 secret store, injected
    # at spawn by _configure_claude_environment when auth_method=bedrock_api_key.
    "aws_bearer_token_bedrock",
    # No longer used (Anthropic-direct chat is not supported); kept on this list so a
    # key an older version stored stays a secret: never in GET /settings, never in config.json.
    "anthropic_api_key",
    # the SwarmAI AWS account's own sign-ins (core/aws_signin): the Identity Center
    # client + tokens, and access keys for the ``keys`` source
    "aws_sso_session",
    "aws_account_keys",
})

DEFAULT_CONFIG: dict[str, Any] = {
    "aws_region": "us-east-1",
    # All three DERIVE from model_registry (the single authority) — never
    # re-add a literal model name here. These used to be hand-written copies
    # that drifted two generations behind the live flagship, so a missing or
    # corrupt config.json silently downgraded the model.
    #
    # available_models is flagship-FIRST: routers/settings.py auto-resets
    # default_model to available_models[0] when the list changes, so a
    # newest-last order would silently select the OLDEST model as default.
    "default_model": FLAGSHIP_MODEL,
    "available_models": default_available_models(),
    "bedrock_model_map": default_bedrock_model_map(),
    "thinking_mode": "adaptive",       # "adaptive" | "enabled" | "disabled"
    "thinking_effort": "high",         # "low" | "medium" | "high" | "xhigh" | "max"
    # Persisted, non-secret. The active auth method chosen at setup, so error
    # remediation (CredentialBanner + spawn pre-flight) can be method-aware: "ada" and
    # "sso" are both Bedrock and only this key tells them apart.
    # Values: "ada" | "sso" | "iam_role" | "bedrock_api_key" (an old "apikey" is moved
    # off at startup by aws_account.retire_anthropic_direct).
    # Written on successful verify.
    "auth_method": None,
    # Persisted display context ("internal" | "external"), mirrors the wizard's
    # detected/toggled deployment context so Settings shows the same card set.
    "deployment_context": None,
    "sandbox_additional_write_paths": "~/.swarm-ai/",
    # The repository workspace: where `artifact_cli bind --url` clones a Brain's code
    # repository, so it has one checkout the person can see and work in (core/repo_placement).
    "repos_dir": "~/SwarmAI-Repos",
    # Where run worktrees (<base>/worktrees) and session worktrees (<base>/session-worktrees)
    # live, outside any hidden folder (core/worktree_base). Takes effect at a daemon start
    # once the roots in effect hold no worktree; routers/settings checks it on write.
    "worktree_base": "~/SwarmAI",
    # The internal toolkit (core/internal_toolkit): the local directory of the person's own
    # private toolkit package (code host profiles, skills, Brain gates, push-scan terms).
    # Empty = <app data dir>/internal/. Set by the person in config.json by hand
    # (PUT /api/settings refuses it: routers/settings._PERSON_ONLY_KEYS); no agent writes
    # the directory (core/protected_paths.toolkit_rules). No such directory = a public install.
    "internal_toolkit_dir": "",
    # the language the person uses the desktop app in ("zh" / "en"), set by the app:
    # what the Inbox writes its own sentences in (core/messages/profile.user_profile)
    "ui_language": "",
    # Where the person sends finished files, added in the Canvas's send-out menu:
    # [{"name", "how"}], both the person's own words. The app writes them into the message
    # box as text and nothing runs them (desktop file-viewer/SendOut.tsx).
    "send_out_destinations": [],
    "sandbox_enabled_default": False,
    "sandbox_auto_allow_bash": True,
    "sandbox_excluded_commands": "docker,ps,pgrep,pkill,top,open,screencapture,osascript,launchctl",
    "sandbox_allow_unsandboxed": False,
    "sandbox_allowed_hosts": "*",
    # Pinned judge for self-eval — DERIVED like the three model fields above.
    # A literal here was a fourth independent "default judge" value (alongside
    # eval_runner's fallback and the Hive seed), and it named a model the seed
    # did not. Short name; resolved to a Bedrock ID via bedrock_model_map /
    # the registry, never passed raw to converse().
    "eval_judge_model": DEFAULT_JUDGE_MODEL,
    # The default idle stop: a running Hive without its own (hive_instances.idle_stop_minutes
    # NULL) idle this many minutes is stopped by the Host, and the next dispatch to it starts
    # it again (core/hive_idle); 0 turns idle stopping off for those Hives.
    "hive_idle_stop_minutes": 120,
    # Elastic Workers image repository (no tag) when it is not the released one
    # (hive/agentcore_provisioner.RELEASED_IMAGE): a build of one's own, set in config.json
    # by hand (PUT /api/settings refuses it: routers/settings._ELASTIC_HIVE_KEYS). Empty = released.
    "hive_agentcore_image": "",
    # The repository SwarmAI itself set hive_agentcore_image to (hive/host_artifacts: its own
    # private ECR repository, holding the Elastic image of a Host build nobody published), so
    # it is told apart from one the person chose and given back to the released one when that
    # holds the Host's build. Written only by the Host (routers/settings._ELASTIC_HIVE_KEYS).
    "hive_agentcore_image_managed": "",
    # Elastic Workers is kept on standby by the Host (hive/agentcore_provisioner.reconcile);
    # False once the person turned it off in Swarm Out › settings, True again when they turn it on
    # (only those routes write it: routers/settings._ELASTIC_HIVE_KEYS).
    "hive_elastic_standby": True,
    # The account row Elastic Workers uses when several AWS accounts are connected in the
    # old mode; only the person's PUT /api/hive/elastic/standby writes it. Empty = none chosen.
    "hive_elastic_account": "",
    # EC2 Hives and Elastic Workers take only public content (core/content_level). Only the
    # person's PUT /api/hive/cloud-public-only writes it (routers/settings._PERSON_ONLY_KEYS).
    "cloud_public_only": False,
    # Voice entry (design 2026-12-18-computer-use §3.5): the transcription engine
    # (core/stt_engines: "transcribe" = Amazon Transcribe, "sensevoice" = on this machine), and
    # the desktop shell's global shortcuts: held to talk, and the stop key registered only while
    # SwarmAI operates an app. The defaults avoid the macOS input-source keys (Ctrl/Cmd+Space,
    # Ctrl+Option+Space) and Force Quit (Cmd+Option+Esc).
    "voice_stt_engine": "transcribe",
    "voice_ptt_shortcut": "Alt+Shift+Space",
    "voice_stop_shortcut": "Alt+Shift+Escape",
}


# ---------------------------------------------------------------------------
# AppConfigManager
# ---------------------------------------------------------------------------


class AppConfigManager:
    """In-memory cached config backed by ``SwarmWS/config.json``.

    **Single source of truth** — config.json is the ONLY place settings
    live.  No DB storage, no env var defaults, no migration from other
    sources.  If the file doesn't exist, it's created from
    ``DEFAULT_CONFIG``.  Legacy ``~/.swarm-ai/config.json`` is migrated
    automatically on first load.

    Typical lifecycle::

        mgr = AppConfigManager()          # or AppConfigManager.instance()
        mgr.load()                        # once at startup
        region = mgr.get("aws_region")    # zero IO
        mgr.update({"aws_region": "eu-west-1"})  # write-through

    Use ``AppConfigManager.instance()`` to get the process-wide singleton
    (avoids creating new objects that re-read the config file).  The
    regular constructor is kept for tests and explicit path overrides.
    """

    _instance: "AppConfigManager | None" = None

    @classmethod
    def instance(cls) -> "AppConfigManager":
        """Return the process-wide singleton (lazy-created on first call).

        The singleton uses the default config path.  Call the constructor
        directly if you need a custom path (e.g. in tests).
        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def _reset_instance(cls) -> None:
        """Reset the singleton — for tests only."""
        cls._instance = None

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path: Path = config_path or (get_swarmws() / "config.json")
        # Secrets live in a SEPARATE file next to config.json — NEVER in
        # config.json itself (which is git-tracked / backed up). This file is
        # 0o600 and gitignored. It is the durable store for SECRET_KEYS so an
        # API key survives a daemon restart (config.json strips secrets by
        # design — see _write_to_disk).
        self._secret_path: Path = self._config_path.parent / "secrets.json"
        # Where a corruption-recovery marker goes. The default config lives in the
        # app data dir, which attention_authority scans; a custom path (tests,
        # tooling) keeps its marker next to itself so it never writes into the
        # live app dir.
        self._marker_dir: Path = (
            get_app_data_dir() if config_path is None else self._config_path.parent
        )
        self._cache: dict[str, Any] | None = None
        # True while config.json is unreadable AND could not be isolated: every
        # write must re-attempt preservation first, or the first update() after
        # a failed isolation would overwrite the very file load() refused to touch.
        self._unpreserved_corrupt: bool = False
        self._loaded_mtime: "float | None" = None

    # -- public API --------------------------------------------------------

    def load(self) -> dict[str, Any]:
        """Load config from file into the in-memory cache.

        Called once at startup.  Migrates from the legacy location
        (``~/.swarm-ai/config.json``) if the new path doesn't exist yet.
        If the file is missing the cache is populated with ``DEFAULT_CONFIG``
        and written to disk. If it is present but unreadable as a JSON object
        (empty, invalid JSON, not a dict) it is first ISOLATED — renamed to
        ``config.json.corrupt-<ts>`` and surfaced via the recovery marker — and
        only then replaced with defaults; if it cannot be isolated it is left
        untouched and the process runs on in-memory defaults (STEERING #20:
        never overwrite a user store you could not preserve).

        Returns:
            The loaded (or default) configuration dict.
        """
        # One-time migration: move legacy ~/.swarm-ai/config.json → SwarmWS/config.json
        if not self._config_path.exists():
            legacy = get_app_data_dir() / "config.json"
            if legacy.is_file() and not legacy.is_symlink():
                try:
                    self._config_path.parent.mkdir(parents=True, exist_ok=True)
                    import shutil
                    shutil.move(str(legacy), str(self._config_path))
                    logger.info("Migrated config.json from %s → %s", legacy, self._config_path)
                except OSError as exc:
                    logger.warning("Failed to migrate legacy config.json: %s", exc)

        self._unpreserved_corrupt = False
        try:
            raw = self._config_path.read_text(encoding="utf-8").strip()
            if not raw:
                raise ValueError("empty file")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("root is not a JSON object")
            # Merge with defaults so new keys are always present
            merged = {**DEFAULT_CONFIG, **data}
            self._cache = merged
            logger.info("Loaded config from %s", self._config_path)
            if offer_new_registry_models(self._cache):
                self._write_to_disk()
        except FileNotFoundError:
            logger.info(
                "Config file not found at %s — creating with defaults",
                self._config_path,
            )
            self._cache = dict(DEFAULT_CONFIG)
            self._write_to_disk()
        except (json.JSONDecodeError, ValueError) as exc:
            self._cache = dict(DEFAULT_CONFIG)
            if self._isolate_corrupt(self._config_path, exc):
                logger.error(
                    "Invalid config at %s (%s) — original isolated, using defaults",
                    self._config_path, _describe_parse_error(exc),
                )
                self._write_to_disk()
            else:
                self._unpreserved_corrupt = True
                logger.error(
                    "Invalid config at %s (%s) could NOT be isolated — left untouched; "
                    "running on in-memory defaults (nothing written)",
                    self._config_path, _describe_parse_error(exc),
                )
        self._loaded_mtime = self._file_mtime()  # incl. a defaults file written above
        # Hydrate secrets from the separate 0o600 store into the cache (never
        # from config.json). This makes SECRET_KEYS durable across restarts.
        self._load_secrets()
        return dict(self._cache)

    def _load_secrets(self) -> None:
        """Merge persisted secrets (secrets.json) into the in-memory cache.

        Secrets are stored separately from config.json so they never enter
        the git-tracked / backed-up config. Missing / invalid file → no-op.
        """
        if self._cache is None:
            return
        try:
            raw = self._secret_path.read_text(encoding="utf-8").strip()
            if not raw:
                return
            data = json.loads(raw)
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in SECRET_KEYS and v:
                        self._cache[k] = v
        except FileNotFoundError:
            return
        except (json.JSONDecodeError, ValueError, OSError) as exc:
            logger.warning("Could not read secrets store (%s): %s", self._secret_path, exc)

    def set_secret(self, key: str, value: str) -> None:
        """Persist a single SECRET_KEYS value to the durable 0o600 secret store.

        Writes to secrets.json (so it survives a daemon restart) and then to the
        cache (so the current process sees it immediately, e.g.
        _configure_claude_environment at the next spawn). NEVER touches config.json.

        Raises ValueError if *key* is not a recognized secret key — this is the
        single sanctioned write path for secrets; arbitrary keys are rejected.
        Raises RuntimeError if secrets.json exists but cannot be read, or cannot
        be parsed AND cannot be preserved — writing would destroy the other keys.
        """
        if key not in SECRET_KEYS:
            raise ValueError(f"{key!r} is not a secret key; use update() for non-secrets")
        if self._cache is None:
            self.load()
        assert self._cache is not None
        self._secret_path.parent.mkdir(parents=True, exist_ok=True)
        # Serialize the read-modify-write across processes. The lock is held on a
        # PERSISTENT sibling lockfile (secrets.json.lock) — NOT on secrets.json
        # itself, because the RMW ends in os.replace() which swaps the inode, so a
        # lock on secrets.json's fd would guard the wrong (old) inode. The lockfile
        # is never replaced, so its inode is stable. Cross-platform via
        # utils.file_lock (fcntl on POSIX, msvcrt on Windows) — imported here (not
        # module-top) so app_config_manager stays importable even where the lock
        # primitive is unavailable, and to avoid a hard dependency at boot. Without
        # this, two concurrent set_secret calls each read the old dict, add their
        # own key, and replace → last writer wins, first key lost (classic
        # lost-update on the shared secret store).
        from utils.file_lock import flock_exclusive, flock_unlock
        lock_path = str(self._secret_path) + ".lock"
        try:
            lock_fd = open(lock_path, "w")
        except OSError as e:
            # A non-writable app-data dir (misprovisioned Hive box, wrong perms)
            # would otherwise surface as a bare 500 on the setup-wizard call.
            # Re-raise with an actionable message instead. set_secret is only
            # invoked from request handlers (never at boot), so this cannot crash
            # the daemon.
            raise RuntimeError(
                f"Cannot open secret lockfile {lock_path!r} — the app data "
                f"directory is not writable ({e}). Check permissions on "
                f"{self._secret_path.parent}."
            ) from e
        try:
            flock_exclusive(lock_fd)
            # Read-modify-write the secret store, preserving other secrets.
            # A missing store starts empty. A store that exists but does not
            # parse as a JSON object still holds the user's OTHER keys, so it is
            # isolated (preserved) before being replaced — never silently reset
            # to {}. A store that cannot be READ at all (permissions, I/O) is not
            # evidence of corruption: refuse, and write nothing.
            existing: dict[str, Any] = {}
            try:
                raw: str | None = self._secret_path.read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                raw = ""
            except UnicodeDecodeError:
                raw = None  # undecodable bytes = unparseable content, not an I/O failure
            except OSError as e:
                raise RuntimeError(
                    f"Cannot read secret store {self._secret_path} ({type(e).__name__}) "
                    f"— refusing to overwrite it."
                ) from e
            if raw is None or raw:
                try:
                    if raw is None:
                        raise ValueError("not valid UTF-8")
                    loaded = json.loads(raw)
                    if not isinstance(loaded, dict):
                        raise ValueError("root is not a JSON object")
                    existing = loaded
                except ValueError as parse_exc:  # JSONDecodeError is a ValueError
                    if not self._isolate_corrupt(self._secret_path, parse_exc):
                        raise RuntimeError(
                            f"Secret store {self._secret_path} is unreadable and could "
                            f"not be preserved — refusing to overwrite it."
                        ) from parse_exc
            existing[key] = value
            # Atomic 0o600 write — a crash can never leave a truncated secrets.json.
            _atomic_write_text(self._secret_path, json.dumps(existing, indent=2) + "\n")
        finally:
            try:
                flock_unlock(lock_fd)
            except OSError:
                pass
            lock_fd.close()
        # Only after the durable write succeeded — a refused write must not leave
        # the process using a secret that would vanish on restart.
        self._cache[key] = value
        logger.info("Secret persisted: %s (secrets.json, 0o600)", key)

    def get(self, key: str, default: Any = None) -> Any:
        """Read a value from the in-memory cache (zero IO).

        If ``load()`` has not been called yet, it is called automatically.
        """
        if self._cache is None:
            self.load()
        return self._cache.get(key, default)  # type: ignore[union-attr]

    def update(self, updates: dict[str, Any]) -> None:
        """Merge *updates* into the cache and persist to disk.

        Secret keys (see ``SECRET_KEYS``) are silently stripped before
        the dict is written to the config file. The cache only changes once
        the write has succeeded, so a refused write never leaves the process
        running on settings that are not on disk.

        Raises:
            RuntimeError: config.json was found unreadable at load(), could not
                be preserved then, and still cannot be — writing would destroy
                it. (Re-checked here first: a file fixed by hand since load(),
                or one that can now be isolated, unblocks the write.)
        """
        if self._cache is None or self._unpreserved_corrupt:
            self.load()  # re-reads a hand-fixed file / retries isolation
        elif self._file_mtime() != self._loaded_mtime:
            # config.json changed since it was read (a hand edit while the daemon runs):
            # merge onto what is on disk, never write the stale cache over it. A file that
            # no longer parses is refused (retryable): never isolate-and-reset here.
            try:
                disk = json.loads(self._config_path.read_text(encoding="utf-8"))
                if not isinstance(disk, dict):
                    raise ValueError("root is not a JSON object")
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"{self._config_path} was edited and no longer parses "
                                   f"({exc}); fix it, then retry") from exc
            secrets = {k: v for k, v in self._cache.items() if k in SECRET_KEYS}
            self._cache = {**DEFAULT_CONFIG, **disk, **secrets}
        if self._unpreserved_corrupt:
            raise RuntimeError(
                f"{self._config_path} is unreadable and could not be preserved — "
                f"refusing to overwrite it. Fix or move the file, then retry."
            )
        assert self._cache is not None
        candidate = {**self._cache, **updates}
        self._write_to_disk(candidate)
        self._cache = candidate
        self._loaded_mtime = self._file_mtime()
        logger.info("Config updated: %s", list(updates.keys()))

    # -- private helpers ----------------------------------------------------

    def _file_mtime(self) -> "float | None":
        try:
            return self._config_path.stat().st_mtime_ns / 1e9
        except OSError:
            return None

    def _write_to_disk(self, data: dict[str, Any] | None = None) -> None:
        """Persist *data* (default: the current cache) to disk, stripping secret keys."""
        data = self._cache if data is None else data
        if data is None:
            return
        if self._unpreserved_corrupt:
            # Defence in depth: update() already refuses in this state; no write
            # path may replace a file that load() could not preserve.
            raise RuntimeError(
                f"{self._config_path} is unreadable and could not be preserved — "
                f"refusing to overwrite it."
            )

        clean = {k: v for k, v in data.items() if k not in SECRET_KEYS}

        self._config_path.parent.mkdir(parents=True, exist_ok=True)

        # Atomic (temp + fsync + os.replace): a crash mid-write must never leave
        # a truncated config.json — that empty/partial file is exactly what
        # load() would then have to treat as corrupt.
        _atomic_write_text(
            self._config_path, json.dumps(clean, indent=2, default=str) + "\n"
        )

    def _isolate_corrupt(self, path: Path, exc: Exception) -> bool:
        """PRESERVE an unreadable store before anything is written in its place.

        Renames ``path`` to ``<name>.corrupt-<ts>`` (``data_safety.isolate_store``,
        never a delete) and records a recovery marker so the recover-vs-discard
        decision is surfaced to the user (``attention_authority``). Returns False
        if the store could NOT be preserved — the caller must then leave it alone.
        The marker reason carries only the error type/position, never file
        content (it is shown in chat; this may be the secret store).
        """
        from core.data_safety import IsolationError, isolate_store, write_recovery_marker

        try:
            isolated = isolate_store(path)
        except IsolationError as iso_exc:
            logger.error("Could not isolate unreadable %s: %s", path, iso_exc)
            # Still tell the user: this is the case they most need to know about
            # (writes to the file are refused until it is fixed or moved). The
            # marker points at the ORIGINAL path, which is still in place. One entry
            # per file: every retry (each update()/set_secret/boot) fails the same
            # way, and the marker only prunes entries whose path disappeared.
            try:
                from core.data_safety import read_recovery_marker

                pending = (read_recovery_marker(self._marker_dir) or {}).get("pending") or []
                if any(Path(e.get("isolated_path", "")) == path for e in pending):
                    return False
                write_recovery_marker(
                    self._marker_dir,
                    isolated_path=path,
                    reason=(
                        f"{path.name} could not be parsed ({_describe_parse_error(exc)}) "
                        f"and could NOT be moved aside ({type(iso_exc).__name__}). It has "
                        f"been left untouched; changes to it are refused until it is "
                        f"fixed or moved."
                    ),
                )
            except Exception as mk_exc:  # noqa: BLE001 — surfacing is best-effort
                logger.error("Failed to write recovery marker for %s: %s", path, mk_exc)
            return False
        try:
            write_recovery_marker(
                self._marker_dir,
                isolated_path=isolated,
                reason=(
                    f"{path.name} could not be parsed ({_describe_parse_error(exc)}) and "
                    f"was isolated instead of overwritten. A fresh {path.name} is now in "
                    f"use; your previous file is preserved."
                ),
            )
        except Exception as mk_exc:  # noqa: BLE001 — surfacing is best-effort; data already preserved
            logger.error("Failed to write recovery marker for %s: %s", isolated, mk_exc)
        return True


#: config.json key: every registry model this install has already been offered. Not in
#: DEFAULT_CONFIG, so PUT /api/settings can neither write nor read it.
OFFERED_MODELS_KEY = "offered_models"


def offer_new_registry_models(cache: dict[str, Any]) -> bool:
    """Add each model the registry has gained since this config last saw it to the
    config's ``available_models``, so a model registered in a release shows in the
    Settings picker after the upgrade, with no "refresh from Bedrock" step.

    A model the registry already offered is never added again, so a model the person
    removed from the list stays removed. A config written before this key existed has
    been offered nothing yet: it gains every registered model it does not list.
    New models go to the END of the list: ``available_models[0]`` and
    ``default_model`` are never changed here (settings.py resets the default to the
    first entry when the list changes through a PUT; a load is not a PUT).

    Returns True when the cache changed and should be written.
    """
    stored = cache.get(OFFERED_MODELS_KEY)
    offered = set(stored) if isinstance(stored, list) else set()
    available = cache.get("available_models")
    if not isinstance(available, list):
        return False
    new = [m for m in MODEL_NAMES if m not in offered and m not in available]
    record = sorted(offered | set(MODEL_NAMES))
    if not new and stored == record:
        return False
    if new:
        cache["available_models"] = [*available, *new]
        logger.info("Offered newly registered models: %s", new)
    cache[OFFERED_MODELS_KEY] = record
    return True


def _describe_parse_error(exc: Exception) -> str:
    """Error type + position only — never the parsed document's content."""
    if isinstance(exc, json.JSONDecodeError):
        return f"JSONDecodeError: {exc.msg} at line {exc.lineno} column {exc.colno}"
    return f"{type(exc).__name__}: {exc}" if isinstance(exc, ValueError) else type(exc).__name__


def _atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically with 0o600 permissions.

    A uniquely-named temp file in the same directory (``mkstemp`` creates it
    0o600) is written, fsync'd and ``os.replace``d onto ``path``. A unique name —
    not a fixed ``<file>.tmp`` — because several AppConfigManager instances can
    write in one process without a shared lock, and a fixed name would let one
    writer's cleanup delete another's temp file mid-write.
    """
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)  # re-assert after replace
    except OSError as exc:
        logger.debug("Could not set file permissions: %s", exc)
