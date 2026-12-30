"""Settings API — generic dict pass-through backed by AppConfigManager.

GET /api/settings returns the full config dict (minus secrets) with
credential status fields injected.  PUT /api/settings accepts any subset
of known config keys and merges them into the config.  No per-field
Pydantic models — DEFAULT_CONFIG is the single source of truth.

Public symbols:

- ``router``                — FastAPI ``APIRouter`` mounted at ``/api/settings``.
- ``get_config_manager``    — Returns the module-level ``AppConfigManager`` instance.
- ``set_config_manager``    — Replaces the module-level instance (for testing / DI).
"""

import asyncio
import json
import logging
import re
from fastapi import APIRouter, Depends, HTTPException, Request

from core.caller_policy import person_only

from config import get_app_data_dir
from core.app_config_manager import AppConfigManager, DEFAULT_CONFIG, SECRET_KEYS
from model_registry import (
    DEFAULT_JUDGE_MODEL,
    MODEL_NAMES,
    effective_thinking_mode,
    geo_for_region,
    is_full_bedrock_id,
    resolve_bedrock_id,
    supported_thinking_modes,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# Keys accepted from PUT requests — only DEFAULT_CONFIG keys minus secrets, and never
# the SwarmAI AWS account / chat path / Hive fleet: only core.aws_account and its own
# routes write those (design 2026-10-31-swarmai-aws-account §5.1).
from core.aws_account import PROTECTED_CONFIG_KEYS as _AWS_ACCOUNT_KEYS  # noqa: E402

#: written only by the person's own routes: whether Elastic Workers is kept on standby and
#: which account it uses (PUT /api/hive/elastic/standby) and its image (config.json by hand). Through this
#: route an agent could undo the person's turn-off or choose the image the standby deploys.
_ELASTIC_HIVE_KEYS = frozenset({"hive_elastic_standby", "hive_agentcore_image", "hive_agentcore_image_managed",
                                "hive_elastic_account"})


#: set by the person in config.json by hand: where the internal toolkit is read from
#: (core/internal_toolkit). Through this route an agent could point it at a directory it
#: writes, and choose the skills, gates and code host profiles SwarmAI reads.
#: ``cloud_public_only``: whether content above public may go to a cloud machine
#: (core/content_level), written only by PUT /api/hive/cloud-public-only.
_PERSON_ONLY_KEYS = frozenset({"internal_toolkit_dir", "cloud_public_only"})

#: written only by ``POST /api/system/auth-method``, which checks the value and re-derives
#: the SwarmAI account from it; through this route either would be stored unchecked.
_SIGN_IN_KEYS = frozenset({"auth_method", "deployment_context"})


def writable_keys(defaults: "dict") -> "frozenset[str]":
    """The keys ``PUT /api/settings`` accepts for a given DEFAULT_CONFIG."""
    return (frozenset(defaults.keys()) - SECRET_KEYS - _AWS_ACCOUNT_KEYS - _ELASTIC_HIVE_KEYS
            - _PERSON_ONLY_KEYS - _SIGN_IN_KEYS)


WRITABLE_KEYS: frozenset[str] = writable_keys(DEFAULT_CONFIG)

#: a global shortcut as the desktop shell writes it: one to four modifiers and one key joined
#: by "+". At least one modifier: a bare key (Space, A) would be taken from every app. The
#: shell checks the same rule before it registers (desktop/src-tauri/src/voice_policy.rs).
_SHORTCUT_RE = re.compile(r"^(?:[A-Za-z]{2,16}\+){1,4}[A-Za-z0-9]{1,16}$")
_SHORTCUT_MODIFIERS = frozenset({"alt", "option", "shift", "ctrl", "control", "cmd", "command", "super", "meta",
                                 "commandorcontrol", "commandorctrl", "cmdorcontrol", "cmdorctrl"})


def _shortcut_ok(value: object) -> bool:
    if not isinstance(value, str) or not _SHORTCUT_RE.match(value):
        return False
    *mods, key = [p.lower() for p in value.split("+")]
    return all(m in _SHORTCUT_MODIFIERS for m in mods) and key not in _SHORTCUT_MODIFIERS

#: the Canvas's send-out destinations: how many, and how long a name and its sentence may be
#: (desktop file-viewer/sendOutDestinations.ts holds the same limits for its form)
_DESTINATIONS_MAX = 20
_DESTINATION_FIELDS = {"name": 40, "how": 500}


def _destinations_ok(value: object) -> bool:
    return (isinstance(value, list) and len(value) <= _DESTINATIONS_MAX
            and all(isinstance(d, dict) and d.keys() == _DESTINATION_FIELDS.keys()
                    and all(isinstance(d[k], str) and d[k].strip() and len(d[k]) <= limit
                            for k, limit in _DESTINATION_FIELDS.items())
                    for d in value))


# Expected types for known config keys — derived from DEFAULT_CONFIG values.
# Used for lightweight type validation on PUT. Keys with None defaults accept any type.
_EXPECTED_TYPES: dict[str, type | None] = {
    k: type(v) if v is not None else None
    for k, v in DEFAULT_CONFIG.items()
    if k not in SECRET_KEYS
}


# ---------------------------------------------------------------------------
# Module-level AppConfigManager instance (set at startup or via DI)
# ---------------------------------------------------------------------------

_config_manager: AppConfigManager | None = None


def get_config_manager() -> AppConfigManager:
    """Return the active ``AppConfigManager`` instance."""
    global _config_manager
    if _config_manager is None:
        _config_manager = AppConfigManager.instance()
    return _config_manager


def set_config_manager(manager: AppConfigManager) -> None:
    """Replace the module-level ``AppConfigManager`` (for startup wiring / tests)."""
    global _config_manager
    _config_manager = manager


# ---------------------------------------------------------------------------
# Credential probing helpers
# ---------------------------------------------------------------------------


def _probe_aws_credentials() -> bool:
    """Whether AWS credentials are available: the SwarmAI account's verified state when
    there is one (core/aws_account; no network here), else the default chain."""
    from core import aws_account
    if aws_account.active():  # set up, and not known to be failing
        return (aws_account.get_record() or {}).get("state") not in (
            aws_account.NEEDS_LOGIN, aws_account.MISMATCH)
    try:
        import boto3
        session = boto3.Session()
        creds = session.get_credentials()
        return creds is not None
    except Exception as exc:  # noqa: BLE001
        # Degrade-OBSERVABLE. False is reported to the UI as "AWS credentials not
        # available", which sends the user to check their credential chain — the wrong
        # place entirely when the real cause was, say, a boto3 import or config-parse
        # failure. Keep the honest-but-conservative False; log the actual reason.
        logger.warning("AWS credential probe failed, reporting unavailable: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Bedrock model discovery
# ---------------------------------------------------------------------------

# Prefix on a SYSTEM_DEFINED inference-profile id that the SDK/CLI resolves to
# a callable model (``_short_name`` strips any other geography too). Discovery
# prefers the main region's geography, then ``global.`` (``_list_bedrock_inference_profiles``).
_BEDROCK_PROFILE_PREFIXES = ("us.anthropic.", "global.anthropic.")


def _bedrock_client():
    """A bedrock control-plane client on the credentials chat uses (NOT a per-Hive-account
    session): the saved Bedrock API key as a bearer token when chat runs on one, else the
    pinned account or the default chain with sigv4 set in code. Isolated for test patching.

    Neither follows ``AWS_BEARER_TOKEN_BEDROCK`` in ``os.environ``: botocore reads it when
    it signs each request, so a client without a signature version set in code listed the
    models of whatever token a chat spawn (or the person's shell) had put there — none
    before the first chat in API-key mode, another account's for an ada/sso sign-in."""
    from botocore.config import Config
    from core import aws_account
    from jobs import bedrock as jb
    key = jb.chat_api_key()
    if key:
        return jb.bearer_client(key, aws_account.region(), Config(), service="bedrock")
    session = aws_account.boto_session()  # no account: boto3's own default session
    return session.client("bedrock", config=jb.sigv4_config(Config()))


def _family_ge_48(short: str) -> bool:
    """True iff ``short`` is a Claude opus/sonnet model of version >= 4.8.

    Version rule: keep ``gen >= 5`` OR ``gen == 4 and minor >= 8``. ``minor`` is
    taken ONLY from a short numeric segment (< 100); a date-snapshot segment
    (e.g. ``20250514``, >= 6 digits) or a non-numeric segment (``v1``) is treated
    as "no minor" (minor 0) — so a bare gen-4 date snapshot is NOT >= 4.8.

    Crash-proof by design (Gate-1 CRITICAL): a no-minor id like ``claude-opus-5``
    splits to ``["5"]`` with no ``parts[1]`` — the ``len(parts) > 1`` guard MUST
    precede any ``parts[1]`` access, or opus-5/sonnet-5 (the highest-priority
    models) raise IndexError and the fail-open endpoint silently empties.
    NOTE: ``short`` here is the RAW ``_short_name`` output — it still carries any
    ``-v1:0`` suffix (that is stripped only in prompt_builder.resolve_model), so
    the tests feed the full-suffix shape.
    """
    for family in ("claude-opus-", "claude-sonnet-"):
        if short.startswith(family):
            parts = short[len(family):].split("-")
            try:
                gen = int(parts[0])
            except (ValueError, IndexError):
                return False
            minor = 0
            # isascii() guard: str.isdigit() is True for non-ASCII digits (e.g.
            # superscript "²") where int() raises — belt-and-suspenders since the
            # endpoint is fail-open (an uncaught raise would silently empty it).
            if len(parts) > 1 and parts[1].isascii() and parts[1].isdigit() and int(parts[1]) < 100:
                minor = int(parts[1])
            return gen >= 5 or (gen == 4 and minor >= 8)
    return False


def _short_name(profile_id: str) -> str:
    """Strip the cross-region prefix from an inference-profile id → short name.

    ``us.anthropic.claude-opus-5`` → ``claude-opus-5``.
    """
    for prefix in _BEDROCK_PROFILE_PREFIXES:
        if profile_id.startswith(prefix):
            return profile_id[len(prefix):]
    # Fallback: strip a leading ``<region>.anthropic.`` / ``anthropic.`` if present.
    return profile_id.split("anthropic.", 1)[-1]


def _list_bedrock_inference_profiles(available_models: list[str]) -> list[dict]:
    """List callable Claude inference profiles via list_inference_profiles.

    Paginated (never truncates a newer model onto a dropped page). Filters to
    SYSTEM_DEFINED Claude models of the opus/sonnet family at version >= 4.8
    (``_family_ge_48`` — excludes fable/haiku/gen-3 and any opus/sonnet < 4.8),
    dedups by short_name preferring the main region's geography, then ``global.``. Returns
    ``[{short_name, bedrock_id, is_new}]`` sorted by name.
    """
    client = _bedrock_client()
    paginator = client.get_paginator("list_inference_profiles")

    # The geography a call from the main region uses ("eu." from eu-west-1) is preferred,
    # then "global.", then any other: the id is callable from where SwarmAI calls it
    # (design docs/design/2026-11-01-bedrock-id-follows-region.md).
    try:
        from core import aws_account
        home = geo_for_region(aws_account.region()) or "us"
    except Exception as exc:  # noqa: BLE001
        logger.warning("model discovery: main region unreadable (%s); preferring us.", exc)
        home = "us"

    def _rank(pid: str) -> int:
        geo = pid.split(".", 1)[0]
        return 0 if geo == home else (1 if geo == "global" else 2)

    # short_name -> bedrock_id (the home geography wins, then global.)
    discovered: dict[str, str] = {}
    for page in paginator.paginate():
        for summary in page.get("inferenceProfileSummaries", []):
            pid = summary.get("inferenceProfileId", "")
            if "claude" not in pid.lower():
                continue
            if summary.get("type") != "SYSTEM_DEFINED":
                continue
            short = _short_name(pid)
            if not short:
                continue
            # Discovery scope: opus/sonnet family, version >= 4.8 only. Excludes
            # fable/haiku/gen-3 and any opus/sonnet below 4.8 (incl. date-snapshots).
            if not _family_ge_48(short):
                continue
            existing = discovered.get(short)
            # the better-ranked geography wins; between equals, the first seen
            if existing is None or _rank(pid) < _rank(existing):
                discovered[short] = pid

    have = set(available_models or [])
    return sorted(
        (
            {"short_name": short, "bedrock_id": bid, "is_new": short not in have}
            for short, bid in discovered.items()
        ),
        key=lambda m: m["short_name"],
    )


# ---------------------------------------------------------------------------
# Generic response builder
# ---------------------------------------------------------------------------


def _build_config_response(cfg: AppConfigManager) -> dict:
    """Build a plain dict response from the config cache.

    Iterates DEFAULT_CONFIG keys (public API only, no _cache access),
    filters SECRET_KEYS, and injects credential status fields.
    """
    clean = {
        k: cfg.get(k, v)
        for k, v in DEFAULT_CONFIG.items()
        if k not in SECRET_KEYS
    }
    clean["aws_credentials_configured"] = _probe_aws_credentials()
    # Derived, read-only: what the DEFAULT model accepts and the mode it actually
    # runs with (model_registry is the one rule). Not in DEFAULT_CONFIG, so not in
    # WRITABLE_KEYS — a PUT carrying them is silently ignored. The stored
    # thinking_mode is reported unchanged alongside.
    default_model = clean.get("default_model")
    clean["supported_thinking_modes"] = supported_thinking_modes(default_model)
    clean["effective_thinking_mode"] = effective_thinking_mode(
        clean.get("thinking_mode"), default_model
    )
    return clean


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("")
async def get_app_configuration():
    """Get current application configuration as a plain dict."""
    cfg = get_config_manager()
    return _build_config_response(cfg)


@router.get("/worktree-base")
async def get_worktree_base() -> dict:
    """Where worktrees live now and, while the setting names another base, why it has not
    taken effect yet: the setting's problem, or the worktrees still in the old roots
    (core/worktree_base.status)."""
    from core.worktree_base import status
    return await asyncio.to_thread(status)


@router.get("/bedrock/models")
async def list_bedrock_models():
    """Discover callable Claude models from Bedrock (auto-discovery, read-only).

    Uses the daemon's default credential chain to call ``list_inference_profiles``
    and returns the account's callable Claude models so the Settings UI can offer
    a newly released model without a hardcoded-table edit.

    Fail-open contract: on ANY AWS error this returns HTTP 200 with
    ``{available: false, error, models: []}`` — never a 5xx, never an empty list
    that looks like "no models" — so the frontend keeps the current picker list.
    """
    cfg = get_config_manager()
    available = cfg.get("available_models", DEFAULT_CONFIG["available_models"]) or []
    try:
        models = await asyncio.to_thread(_list_bedrock_inference_profiles, available)
        return {"available": True, "error": None, "models": models}
    except Exception as exc:  # noqa: BLE001 — fail-open: any AWS/boto error degrades gracefully
        # Log the full exception server-side; return only a coarse, class-level
        # reason to the client. boto errors put the ARN/account-id in the first
        # ~60 chars, so ANY prefix of str(exc) can leak them — return the exception
        # TYPE + a fixed hint instead of the message body.
        logger.warning("Bedrock model discovery failed: %s", exc)
        reason = type(exc).__name__
        return {
            "available": False,
            "error": f"Bedrock discovery unavailable ({reason}) — check AWS credentials / daemon log",
            "models": [],
        }


@router.put("", dependencies=[Depends(person_only("changing the app's settings"))])
async def update_app_configuration(request: Request):
    """Update application configuration (partial update, generic dict).

    Accepts any JSON object. Only keys present in DEFAULT_CONFIG (minus
    secrets) are accepted — unknown keys are silently discarded.
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail="Request body must be valid JSON")
    cfg = get_config_manager()

    # Whitelist to known config keys only
    updates = {k: v for k, v in body.items() if k in WRITABLE_KEYS}

    # Lightweight type validation — reject values that don't match DEFAULT_CONFIG types
    for k, v in list(updates.items()):
        expected = _EXPECTED_TYPES.get(k)
        if expected is not None and v is not None and not isinstance(v, expected):
            raise HTTPException(
                status_code=422,
                detail=f"Invalid type for '{k}': expected {expected.__name__}, got {type(v).__name__}",
            )

    # repos_dir: where bind --url clones a Brain's repository. Empty resets the default;
    # a folder a repository may not be cloned into (SwarmWS, the home directory itself,
    # a credential location...) is refused here, not only at the next clone.
    if "repos_dir" in updates:
        from core.repo_placement import DEFAULT_REPOS_DIR, repos_dir_refusal
        value = (updates["repos_dir"] or "").strip()
        why = repos_dir_refusal(value)
        if why:
            raise HTTPException(status_code=422, detail=f"repos_dir: {why}")
        updates["repos_dir"] = value or DEFAULT_REPOS_DIR

    # worktree_base: where worktrees live (core/worktree_base). Empty resets the default;
    # a base the switch would refuse is refused here too, so the page says why at once.
    if "worktree_base" in updates:
        from core.worktree_base import DEFAULT as WT_DEFAULT, refusal as wt_refusal
        value = (updates["worktree_base"] or "").strip() or WT_DEFAULT
        why = wt_refusal(value)
        if why:
            raise HTTPException(status_code=422, detail=f"worktree_base: {why}")
        updates["worktree_base"] = value

    # Compute effective state BEFORE persisting
    effective_available = updates.get(
        "available_models",
        cfg.get("available_models", DEFAULT_CONFIG["available_models"]),
    )

    # Validation: available_models may never be emptied.
    #
    # Hoisted OUT of the auto-reset branch below: while it lived there it was
    # gated on `"default_model" not in updates`, so co-sending both keys
    # bypassed it entirely and persisted an empty list (and skipped the
    # default-model membership check too, since an empty list is falsy).
    if "available_models" in updates and not effective_available:
        raise HTTPException(
            status_code=400,
            detail=(
                "available_models cannot be empty — default_model would have "
                "no valid value"
            ),
        )

    # Validation: default_model must be in available_models
    if "default_model" in updates and effective_available:
        if updates["default_model"] not in effective_available:
            raise HTTPException(
                status_code=400,
                detail="default_model must be in available_models",
            )

    # voice entry: an engine core.stt_engines knows, and shortcuts the desktop shell can parse
    # (it reports one it cannot register when it registers it)
    if "voice_stt_engine" in updates:
        from core.stt_engines import ENGINES
        if updates["voice_stt_engine"] not in ENGINES:
            raise HTTPException(status_code=422, detail=f"voice_stt_engine must be one of {sorted(ENGINES)}")
    for key in ("voice_ptt_shortcut", "voice_stop_shortcut"):
        if key in updates and not _shortcut_ok(updates[key]):
            raise HTTPException(status_code=422, detail=f"{key} must be one to four modifiers and a key "
                                                        "joined by '+', e.g. Alt+Shift+Space")
    effective_ptt = updates.get("voice_ptt_shortcut", cfg.get("voice_ptt_shortcut", DEFAULT_CONFIG["voice_ptt_shortcut"]))
    effective_stop = updates.get("voice_stop_shortcut", cfg.get("voice_stop_shortcut", DEFAULT_CONFIG["voice_stop_shortcut"]))
    if ({"voice_ptt_shortcut", "voice_stop_shortcut"} & updates.keys()
            and str(effective_ptt).lower() == str(effective_stop).lower()):
        raise HTTPException(status_code=422, detail="the push-to-talk and stop shortcuts must differ")

    # ui_language: the app's language, mirrored by the desktop (i18n/syncUiLanguage.ts)
    if "ui_language" in updates and updates["ui_language"] not in ("", "zh", "en"):
        raise HTTPException(status_code=422, detail="ui_language must be zh, en or empty")

    if "send_out_destinations" in updates and not _destinations_ok(updates["send_out_destinations"]):
        raise HTTPException(status_code=422, detail=(
            f"send_out_destinations must be at most {_DESTINATIONS_MAX} entries, each with a name "
            f"(up to {_DESTINATION_FIELDS['name']} characters) and how (up to {_DESTINATION_FIELDS['how']})"))

    # Validation: thinking_mode must be one of the valid values
    _VALID_THINKING_MODES = {"adaptive", "enabled", "disabled"}
    if "thinking_mode" in updates:
        if updates["thinking_mode"] not in _VALID_THINKING_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"thinking_mode must be one of {sorted(_VALID_THINKING_MODES)}",
            )

    # Validation: thinking_effort must be one of the valid values
    _VALID_THINKING_EFFORTS = {"low", "medium", "high", "xhigh", "max"}
    if "thinking_effort" in updates:
        if updates["thinking_effort"] not in _VALID_THINKING_EFFORTS:
            raise HTTPException(
                status_code=400,
                detail=f"thinking_effort must be one of {sorted(_VALID_THINKING_EFFORTS)}",
            )

    # Validation: eval_judge_model must be RESOLVABLE to a Bedrock ID.
    #
    # This gate's absence was the root cause of a real defect: the live config
    # pinned a judge model that resolved through neither the config's
    # bedrock_model_map nor the model registry, so eval_runner silently
    # substituted a different model and the CONFIGURED judge never ran. Every
    # sibling field here was validated; this one was not, so nothing stopped an
    # unresolvable value from being persisted.
    #
    # ⚠️ Checked against the EFFECTIVE POST-MERGE state, because the invariant is
    # about the RESULTING config: keying it on `"eval_judge_model" in updates`
    # alone left a mirror gap where `PUT {"bedrock_model_map": {…shrunk…}}`
    # returned 200 while orphaning the ALREADY-STORED judge.
    #
    # ⚠️ But a 400 fires ONLY when this PUT actually touches one of the two
    # fields involved. A pre-existing orphan (every Hive shipped before the seed
    # was fixed stored an unresolvable judge) must NOT make an unrelated PUT
    # fail: hard-400ing there would mean a user who edits `thinking_effort`
    # cannot save ANY setting until they hand-edit config.json — a broken
    # upgrade path, and a rejection naming a field they never touched. Such an
    # orphan is SELF-HEALED to the registry default with a loud warning, exactly
    # mirroring the `default_model` auto-reset below.
    _judge_fields_touched = bool(
        {"eval_judge_model", "bedrock_model_map"} & updates.keys()
    )
    effective_judge = updates.get(
        "eval_judge_model",
        cfg.get("eval_judge_model", DEFAULT_CONFIG["eval_judge_model"]),
    )
    effective_map = updates.get(
        "bedrock_model_map",
        cfg.get("bedrock_model_map", DEFAULT_CONFIG["bedrock_model_map"]),
    ) or {}
    if effective_judge:
        # A full inference-profile ID or a custom-model / provisioned-throughput
        # ARN is passed through unchanged by get_bedrock_model_id (config.py
        # documents that ARN passthrough), so those must NOT be rejected here —
        # a narrower check would 400 a legitimate existing deployment.
        is_full_id = is_full_bedrock_id(effective_judge)  # any geography, or an ARN
        resolvable = (
            is_full_id
            or effective_judge in effective_map
            or resolve_bedrock_id(effective_judge) is not None
        )
        if not resolvable:
            if _judge_fields_touched:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"eval_judge_model {effective_judge!r} would not be resolvable "
                        f"to a Bedrock model ID after this update — use a full "
                        f"<geo>.anthropic.*/arn: ID, a key of bedrock_model_map, or one "
                        f"of {sorted(MODEL_NAMES)}"
                    ),
                )
            # Pre-existing orphan reached via an unrelated PUT → self-heal loudly.
            logger.warning(
                "stored eval_judge_model %r is not resolvable (legacy config) — "
                "resetting to %s so the configured judge is the one that runs",
                effective_judge, DEFAULT_JUDGE_MODEL,
            )
            updates["eval_judge_model"] = DEFAULT_JUDGE_MODEL

    # Auto-reset default_model when available_models changed.
    #
    # `effective_available` is used (not `updates["available_models"]`) so an
    # EMPTY list is handled instead of silently skipped: `PUT
    # {"available_models": []}` used to return 200 and leave default_model
    # pointing at a model no longer offered — the same mirror gap as above.
    if "available_models" in updates and "default_model" not in updates:
        current_default = cfg.get("default_model", DEFAULT_CONFIG["default_model"])
        new_models = updates["available_models"]
        # An empty list was already rejected above (hoisted out of this branch
        # so co-sending default_model cannot bypass it), so new_models is
        # non-empty here.
        if current_default not in new_models:
            updates["default_model"] = new_models[0]

    # Single atomic update — validated state only
    if updates:
        cfg.update(updates)

    return _build_config_response(cfg)


# ---------------------------------------------------------------------------
# Open Tabs persistence (filesystem-first: ~/.swarm-ai/open_tabs.json)
# ---------------------------------------------------------------------------

_OPEN_TABS_FILE = "open_tabs.json"


def _get_open_tabs_path():
    """Return the path to ``~/.swarm-ai/open_tabs.json``."""
    return get_app_data_dir() / _OPEN_TABS_FILE


def owned_session_ids() -> set[str] | None:
    """session_ids a live frontend window currently has open (R6 §9.9).

    The canonical "is this chat session owned by a window?" signal, shared by
    the orphan reaper (lifecycle_manager) and orphan-only eviction
    (session_router). Source of truth is ``open_tabs.json`` (written by the
    frontend on every tab add/remove/switch).

    Returns ``None`` (NOT an empty set) when ownership is UNKNOWABLE — file
    missing, unreadable, or malformed. Callers MUST treat ``None`` as "fail
    safe: reap/evict no orphan this cycle" so a transient read error can never
    be misread as "no tabs open → everything is an orphan". An empty set is a
    DIFFERENT, trustworthy fact ("a window is connected, reports zero tabs").
    The Swarm Out session the backend started and no tab shows yet
    (``core.swarm_hub.owned``) counts as owned too.
    """
    try:
        path = _get_open_tabs_path()
        if not path.exists():
            return None  # unknowable — never reap on absence
        data = json.loads(path.read_text(encoding="utf-8"))
        tabs = (data or {}).get("tabs", [])
        if not isinstance(tabs, list):
            return None  # malformed — fail safe
        owned = {
            t["sessionId"]
            for t in tabs
            if isinstance(t, dict) and t.get("sessionId")
        }
        # the Swarm Out session the backend started while the Swarm Out tab had none:
        # the tab's own once it adopts it, never an orphan before (core/swarm_hub)
        from core import swarm_hub
        hub = swarm_hub.owned()
        if hub:
            owned.add(hub)
        return owned
    except Exception as exc:  # GC19: surface, never silently swallow
        logger.warning("owned_session_ids: open_tabs read failed (%s)", exc)
        return None


@router.get("/open-tabs")
async def get_open_tabs():
    """Read persisted open-tab state from the filesystem."""
    path = _get_open_tabs_path()

    # exists() + read_text() are blocking FS I/O — off the event loop in one worker
    # thread (run_6ea3cb12), never directly on the loop.
    def _read():
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    try:
        return await asyncio.to_thread(_read)
    except Exception as exc:
        logger.warning("Failed to read open_tabs.json: %s", exc)
        return None


@router.put("/open-tabs")
async def save_open_tabs(request: dict, http_request: Request):
    """Write open-tab state to the filesystem. The person's only (the app's tab strip is
    its one writer): the file says which sessions a window owns and which one is the
    Swarm Out tab's, where the backend sends Swarm's own work (core/swarm_hub), so no
    agent, job or channel session may rewrite it (403)."""
    from core import caller_identity
    caller_identity.require_person(caller_identity.of_request(http_request), "saving the open tabs")
    if "tabs" not in request or not isinstance(request.get("tabs"), list):
        raise HTTPException(status_code=422, detail="'tabs' array is required")

    path = _get_open_tabs_path()

    # mkdir + write_text are blocking FS I/O — off the event loop in one worker
    # thread (run_6ea3cb12).
    def _write():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(request, indent=2), encoding="utf-8")

    # a tab was opened, closed or switched to: the person is active, so the
    # model-access warmer keeps the next cold start's model check cached
    from core import model_access_warmer
    model_access_warmer.note_activity()
    try:
        await asyncio.to_thread(_write)
        return {"status": "ok"}
    except Exception as exc:
        logger.error("Failed to write open_tabs.json: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to persist open tabs: {exc}")
