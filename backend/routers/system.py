"""System status API endpoints."""
import asyncio
import json as _json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import boto3
from fastapi import APIRouter, Depends, Request

from core.caller_policy import person_only
from pydantic import BaseModel

from config import get_bedrock_model_id, get_app_data_dir
from jobs.paths import PORT_FILE
from database import db
from core.agent_defaults import build_agent_config, DEFAULT_AGENT_ID
from core.app_config_manager import AppConfigManager, DEFAULT_CONFIG
from core.initialization_manager import initialization_manager
from core.prerequisites import check_prerequisites
from core.swarm_workspace_manager import swarm_workspace_manager
from channels.gateway import channel_gateway

logger = logging.getLogger(__name__)

router = APIRouter()


class DatabaseStatus(BaseModel):
    """Database health status."""
    healthy: bool
    error: Optional[str] = None
    size_mb: Optional[float] = None  # DB file size on disk


class AgentStatus(BaseModel):
    """SwarmAgent status."""
    ready: bool
    name: Optional[str] = None
    skills_count: int = 0
    mcp_servers_count: int = 0


class ChannelGatewayStatus(BaseModel):
    """Channel gateway status.

    Attributes:
        running: Whether the gateway is actively running (not shutting down).
        startup_state: Lifecycle state — one of ``"not_started"``,
            ``"starting"``, ``"started"``, or ``"failed"``.
    """
    running: bool
    startup_state: str = "not_started"


class SwarmWorkspaceStatus(BaseModel):
    """Swarm Workspace initialization status."""
    ready: bool
    name: Optional[str] = None
    path: Optional[str] = None


class PrerequisiteItem(BaseModel):
    """One machine prerequisite check (core.prerequisites).

    ``ok`` is ``None`` when the check could not run; ``hint`` then says why.
    """
    name: str  # "git" | "git_bash"
    ok: Optional[bool] = None
    hint: str = ""


class SystemStatusResponse(BaseModel):
    """System initialization status response.

    Attributes:
        database: Database health status.
        agent: SwarmAgent readiness status.
        channel_gateway: Channel gateway running and startup state.
        swarm_workspace: Workspace initialization status.
        initialized: Overall readiness flag (all critical components ready).
        initialization_mode: How the backend was initialized
            (``'first_run'``, ``'quick_validation'``, or ``'reset'``).
        initialization_complete: Persistent flag from the database.
        startup_time_ms: Total backend startup duration in milliseconds,
            or ``None`` if not yet available.
        phase_timings: Per-phase durations (e.g. ``database_ms``,
            ``workspace_ms``), or ``None`` if not yet available.
        timestamp: ISO 8601 UTC timestamp of the response.
        prerequisites: Machine prerequisite checks (git; Git Bash on Windows).
        data_dir: The backend's app data directory.
    """
    database: DatabaseStatus
    agent: AgentStatus
    channel_gateway: ChannelGatewayStatus
    swarm_workspace: SwarmWorkspaceStatus
    initialized: bool
    initialization_mode: str  # 'first_run', 'quick_validation', or 'reset'
    initialization_complete: bool  # The persistent flag value
    onboarding_complete: bool = False  # True after first-run onboarding wizard
    startup_time_ms: Optional[float] = None
    phase_timings: Optional[dict[str, float]] = None
    timestamp: str
    prerequisites: list[PrerequisiteItem] = []
    data_dir: str = ""


class ResetToDefaultsResponse(BaseModel):
    """Response for reset-to-defaults endpoint."""
    success: bool
    error: Optional[str] = None


# ── Resource observability models ──────────────────────────────────

class SystemMemoryResponse(BaseModel):
    """System RAM snapshot."""
    total_mb: float
    available_mb: float
    used_mb: float
    percent_used: float
    pressure_level: str  # ok | warning | critical


class ProcessMetricsResponse(BaseModel):
    """Per-subprocess resource metrics."""
    pid: int
    session_id: str
    rss_mb: float
    cpu_percent: float
    num_threads: int
    state: str
    uptime_seconds: float


class SpawnBudgetResponse(BaseModel):
    """Spawn gate decision."""
    can_spawn: bool
    reason: str
    available_mb: float
    estimated_cost_mb: float
    headroom_mb: float


class MaxTabsResponse(BaseModel):
    """Dynamic tab limit and memory pressure level."""
    max_tabs: int
    chat_max: int  # max_tabs - 1 (1 slot reserved for channel); includes the Swarm Out tab
    memory_pressure: str  # ok | warning | critical


class SystemResourcesResponse(BaseModel):
    """Full resource observability surface."""
    memory: SystemMemoryResponse
    spawn_budget: SpawnBudgetResponse
    processes: list[ProcessMetricsResponse]
    total_subprocess_rss_mb: float
    timestamp: str


@router.get("/status", response_model=SystemStatusResponse)
async def get_system_status() -> SystemStatusResponse:
    """Get current system initialization status.
    
    Returns the status of all system components:
    - Database health
    - SwarmAgent readiness with bound skills/MCP servers count
    - Channel gateway running status
    - Swarm Workspace initialization status with name and path
    - Overall initialization status (true only if all components ready)
    - Machine prerequisites (git; Git Bash on Windows) and the app data directory
    """
    # Check database health
    db_healthy = False
    db_error: Optional[str] = None
    db_size_mb: Optional[float] = None
    try:
        db_healthy = await db.health_check()
        # Report DB file size for storage monitoring
        db_path = Path(db.db_path) if hasattr(db, "db_path") else None
        if db_path and db_path.exists():
            db_size_mb = round(db_path.stat().st_size / (1024 * 1024), 2)
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        db_error = str(e)

    database_status = DatabaseStatus(healthy=db_healthy, error=db_error, size_mb=db_size_mb)
    
    # Check SwarmAgent status
    agent_ready = False
    agent_name: Optional[str] = None
    skills_count = 0
    mcp_servers_count = 0
    
    try:
        agent = await build_agent_config(DEFAULT_AGENT_ID)
        if agent:
            agent_ready = True
            agent_name = agent.get("name")
            # Count bound skills and MCP servers
            skill_names = agent.get("allowed_skills", [])
            mcp_ids = agent.get("mcp_ids", [])
            skills_count = len(skill_names) if skill_names else 0
            mcp_servers_count = len(mcp_ids) if mcp_ids else 0
    except Exception as e:
        logger.error(f"Failed to get default agent: {e}")
    
    agent_status = AgentStatus(
        ready=agent_ready,
        name=agent_name,
        skills_count=skills_count,
        mcp_servers_count=mcp_servers_count
    )
    
    # Check channel gateway status
    # Gateway is considered running if it has been started (not shutting down)
    gateway_running = not channel_gateway._shutting_down
    
    channel_gateway_status = ChannelGatewayStatus(
        running=gateway_running,
        startup_state=channel_gateway.startup_state,
    )
    
    # Check Swarm Workspace status
    workspace_ready = False
    workspace_name: Optional[str] = None
    workspace_path: Optional[str] = None
    
    try:
        workspace_config = await db.workspace_config.get_config()
        if workspace_config:
            workspace_ready = True
            workspace_name = workspace_config.get("name")
            # Expand {app_data_dir} placeholder to actual path
            raw_path = workspace_config.get("file_path")
            workspace_path = swarm_workspace_manager.expand_path(raw_path) if raw_path else None
    except Exception as e:
        logger.error(f"Failed to get workspace config: {e}")
    
    swarm_workspace_status = SwarmWorkspaceStatus(
        ready=workspace_ready,
        name=workspace_name,
        path=workspace_path
    )
    
    # Overall initialization: all critical components must be ready.
    # When no channels are configured (startup_state == "not_started"),
    # the gateway's running flag is irrelevant — the user simply has no
    # channels, so we don't gate readiness on the gateway.
    gateway_ok = (
        channel_gateway_status.startup_state == "not_started"
        or channel_gateway_status.running
    )
    initialized = (
        database_status.healthy and
        agent_status.ready and
        gateway_ok and
        swarm_workspace_status.ready
    )
    
    # Get initialization status from InitializationManager
    # Validates: Requirements 5.1, 5.2, 5.3
    init_status = await initialization_manager.get_initialization_status()
    initialization_mode = init_status.get("mode", "unknown")
    initialization_complete = init_status.get("initialization_complete", False)
    
    # ISO 8601 timestamp
    timestamp = datetime.now(timezone.utc).isoformat()
    
    # Read onboarding_complete flag from app_settings
    onboarding_complete = False
    try:
        settings = await db.app_settings.get("default")
        if settings:
            onboarding_complete = bool(settings.get("onboarding_complete", 0))
    except Exception:
        pass

    # Machine prerequisites. The checks may run a short subprocess, so they run
    # off the event loop; they never raise, the guard is only belt and braces.
    try:
        prerequisites = await asyncio.to_thread(check_prerequisites)
    except Exception:
        logger.exception("Prerequisite checks failed")
        prerequisites = []

    # Lazy import to avoid circular dependency (main -> routers -> system -> main).
    import main as _main_module

    return SystemStatusResponse(
        database=database_status,
        agent=agent_status,
        channel_gateway=channel_gateway_status,
        swarm_workspace=swarm_workspace_status,
        initialized=initialized,
        initialization_mode=initialization_mode,
        initialization_complete=initialization_complete,
        onboarding_complete=onboarding_complete,
        startup_time_ms=_main_module._startup_time_ms,
        phase_timings=_main_module._phase_timings,
        timestamp=timestamp,
        prerequisites=prerequisites,
        data_dir=str(get_app_data_dir()),
    )


# ── Onboarding endpoints ──────────────────────────────────────────────


def _get_auth_config(override: Optional[dict] = None) -> dict:
    """Read auth-related config from AppConfigManager.

    If ``override`` is provided (from a verify-auth request body), its
    recognized keys are merged over the stored config — so a caller can verify
    a NOT-YET-PERSISTED auth config (onboarding wizard) without writing it to
    disk first. Only known auth keys are honored; unknown keys are ignored.
    """
    try:
        config = AppConfigManager.instance()
        base = {
            "use_bedrock": config.get("use_bedrock", True),
            "aws_region": config.get("aws_region", "us-east-1"),
            "default_model": config.get("default_model", DEFAULT_CONFIG["default_model"]),
            "bedrock_model_map": config.get("bedrock_model_map"),
            "anthropic_base_url": config.get("anthropic_base_url"),
            "auth_method": config.get("auth_method"),
            # Persisted secret (durable store) — so verify-auth can validate a
            # token the user entered in-app without it being in os.environ.
            "aws_bearer_token_bedrock": config.get("aws_bearer_token_bedrock"),
        }
    except Exception:
        # AppConfigManager not initialized (e.g., during tests)
        base = {
            "use_bedrock": True,
            "aws_region": "us-east-1",
            "default_model": DEFAULT_CONFIG["default_model"],
            "bedrock_model_map": None,
            "anthropic_base_url": None,
            "auth_method": None,
            "aws_bearer_token_bedrock": None,
        }
    if override:
        for k in (
            "aws_region", "default_model", "anthropic_base_url",
            "auth_method", "aws_bearer_token_bedrock",
        ):
            if k in override and override[k] is not None:
                base[k] = override[k]
    return base


def _auth_error(error: str, error_type: str, fix_hint: str) -> dict:
    """Build a standardized auth error response."""
    return {
        "success": False,
        "error": error,
        "error_type": error_type,
        "fix_hint": fix_hint,
    }


@router.post("/verify-auth")
async def verify_auth(request: Request):
    """Verify LLM authentication by making a minimal API call.

    Accepts an OPTIONAL JSON body (aws_region, auth_method, default_model,
    anthropic_base_url, aws_bearer_token_bedrock) merged over the stored config — so the onboarding wizard
    can verify a config the user has entered but NOT yet persisted, and only
    persist it AFTER a successful verify. An empty/absent body falls back to the
    stored config (the Settings-tab caller sends no body).

    Then Bedrock: one bedrock-runtime call with max_tokens=1 (chat always runs on
    Bedrock; Anthropic-direct keys are no longer supported).

    Always returns 200 -- success/failure is in the response body.
    """
    # Tolerate an empty/non-JSON body — request.json() raises on empty content.
    override: dict = {}
    try:
        parsed = await request.json()
        if isinstance(parsed, dict):
            override = parsed
    except Exception:
        override = {}

    config = _get_auth_config(override=override)
    return await _verify_bedrock(config)


class SetBearerTokenRequest(BaseModel):
    bearer_token: str


class SetAuthMethodRequest(BaseModel):
    method: str  # "ada" | "sso" | "iam_role" | "bedrock_api_key"
    deployment_context: Optional[str] = None  # "internal" | "external"


_VALID_AUTH_METHODS = {"ada", "sso", "iam_role", "bedrock_api_key"}


@router.post("/bedrock-api-key", dependencies=[Depends(person_only("storing a Bedrock API key"))])
async def set_bedrock_api_key(req: SetBearerTokenRequest):
    """Persist the user's Bedrock bearer token (AWS_BEARER_TOKEN_BEDROCK).

    The ONLY sanctioned write path for the token
    (never via PUT /settings, which strips secrets). NEVER echoed back. After
    this, _configure_claude_environment injects it as AWS_BEARER_TOKEN_BEDROCK
    into the SDK env at the next spawn (no daemon relaunch) when
    auth_method=="bedrock_api_key", and verify-auth can validate it.
    """
    token = (req.bearer_token or "").strip()
    if not token:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="bearer_token must be non-empty")
    AppConfigManager.instance().set_secret("aws_bearer_token_bedrock", token)
    return {"status": "ok", "configured": True}


@router.post("/auth-method", dependencies=[Depends(person_only("changing how SwarmAI signs in"))])
async def set_auth_method(req: SetAuthMethodRequest):
    """Persist the chosen auth method (+ optional deployment_context).

    Non-secret. Lets error remediation (CredentialBanner / spawn pre-flight) be
    method-aware — use_bedrock alone can't distinguish ada from sso.
    """
    if req.method not in _VALID_AUTH_METHODS:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail=f"method must be one of {sorted(_VALID_AUTH_METHODS)}",
        )
    updates: dict = {"auth_method": req.method}
    if req.deployment_context in ("internal", "external"):
        updates["deployment_context"] = req.deployment_context
    AppConfigManager.instance().update(updates)
    # The SwarmAI account follows the sign-in the user just chose (design
    # 2026-10-31-swarmai-aws-account §5.6; the wizard owns it from step 4).
    try:
        from core import aws_account, executors
        await executors.run_in("aws_account", aws_account.rederive, AppConfigManager.instance())
    except Exception:  # noqa: BLE001 — the method is saved; the record catches up at next start
        logger.warning("aws_account: re-deriving after a sign-in change failed", exc_info=True)

    # Eager cleanup on switch AWAY from bedrock_api_key (Meta-review MED,
    # run_9d9f7dff): the spawn-path clear in _configure_claude_environment is
    # LAZY (fires only on the next chat spawn). Between the switch and that
    # spawn, job executors / managed services that snapshot os.environ would
    # inherit the now-wrong bearer token. Pop it immediately (under _env_lock,
    # keyed on the "we-injected" marker so a user's ambient export is untouched)
    # to shrink the stale window to zero.
    if req.method != "bedrock_api_key":
        from core import claude_environment as _ce
        async with _ce._env_lock:
            if _ce._injected_bearer_token is not None and \
                    os.environ.get("AWS_BEARER_TOKEN_BEDROCK") == _ce._injected_bearer_token:
                os.environ.pop("AWS_BEARER_TOKEN_BEDROCK", None)
                _ce._injected_bearer_token = None
    return {"status": "ok", "auth_method": req.method}


async def _verify_bedrock(config: dict) -> dict:
    """Verify Bedrock auth with a minimal invoke.

    Each verify builds a client that carries exactly the credentials it is asked to
    test, and touches no process environment:

    - ``bedrock_api_key``: ``jobs.bedrock.bearer_client`` — a client of its own botocore
      session whose token provider returns this config's key, with
      ``signature_version="bearer"``. The key may not be saved yet and is often not in
      ``os.environ`` (no chat has run in API-key mode).
    - any other (sigv4) method: the default credential chain with
      ``signature_version="v4"`` set in code.

    Why not ``AWS_BEARER_TOKEN_BEDROCK`` in ``os.environ``: botocore reads that variable
    when it SIGNS each request, both to choose bearer over sigv4 (when no signature
    version is set in code) and for the token itself — not when the client is built.
    Setting it only around ``boto3.client(...)`` left the request without a token, and
    keeping it set for the ~15 s call would expose it to every other reader of the
    process-global environment (chat spawns under ``core.claude_environment._env_lock``,
    job executors) and need that lock across a network call. The same per-request choice
    is why the sigv4 client pins v4: a token a concurrent spawn puts in the environment
    would otherwise switch this verify to bearer mid-call. So no lock is taken here.
    """
    region = config.get("aws_region", "us-east-1")
    model = config.get("default_model", DEFAULT_CONFIG["default_model"])
    # the id's profile geography follows the region this verify calls from
    bedrock_model = get_bedrock_model_id(model, config.get("bedrock_model_map"), region=region)
    # Use a bearer token only when THIS verify is for the bedrock_api_key method
    # (else a stray persisted token could shadow a legit sigv4 verify).
    bearer_token = (
        config.get("aws_bearer_token_bedrock")
        if config.get("auth_method") == "bedrock_api_key"
        else None
    )

    start = time.monotonic()
    try:
        # Bounded timeouts so an unreachable/slow AWS returns an error in
        # seconds instead of hanging the "Verify Connection" spinner for the
        # ~60s botocore default × retries. Matches the timeout pattern used at
        # every other Bedrock call site (memory_extractor, embedding_client,
        # summarization, …). max_attempts=1 = no silent retry storm on verify.
        from botocore.config import Config as _BotoConfig
        from jobs.bedrock import bearer_client, sigv4_config
        _verify_cfg = _BotoConfig(
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 1},
        )
        if bearer_token:
            client = bearer_client(bearer_token, region, _verify_cfg)
        else:
            client = boto3.client(
                "bedrock-runtime", region_name=region, config=sigv4_config(_verify_cfg)
            )

        def _invoke():
            return client.invoke_model(
                modelId=bedrock_model,
                contentType="application/json",
                accept="application/json",
                body=_json.dumps({
                    "anthropic_version": "bedrock-2023-05-31",
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "hi"}],
                }),
            )
        # Blocking network call off the event loop.
        resp = await asyncio.to_thread(_invoke)
        latency = int((time.monotonic() - start) * 1000)
        _ledger_probe(resp, bedrock_model)
        return {
            "success": True,
            "model": model,
            "bedrock_model": bedrock_model,
            "region": region,
            "latency_ms": latency,
        }
    except Exception as e:
        error_str = str(e)
        # #4b: the raw boto/botocore exception string routinely carries the
        # inference-profile ARN, account-id, and request-id. Log it server-side
        # for debugging, but NEVER return it in the client-facing `error` field
        # (it is forwarded to the frontend and into frontend.log). The actionable
        # guidance lives in fix_hint; error_type below is classified from the RAW
        # string BEFORE generalization, so classification is unaffected.
        logger.warning("Bedrock verify failed (raw): %s", error_str)

        # Remediation must match the user's ACTUAL auth method — never hardcode
        # ADA (an Amazon-internal command) for an SSO / bedrock_api_key user
        # (F1). _verify_bedrock is only reached for Bedrock methods
        # (ada/sso/iam_role/bedrock_api_key), so remediation_for covers the set;
        # a None method (unpersisted onboarding) returns the safe generic
        # fallback rather than ADA jargon.
        from core.auth_remediation import remediation_for
        _rem_fix = remediation_for(config.get("auth_method"))["fix_text"]

        if "ExpiredToken" in error_str or "expired" in error_str.lower():
            return _auth_error("Credentials expired.", "expired_credentials", _rem_fix)
        if "InvalidIdentityToken" in error_str or "UnrecognizedClient" in error_str:
            return _auth_error("Credentials invalid.", "invalid_credentials", _rem_fix)
        if "not authorized" in error_str.lower() or "AccessDenied" in error_str:
            run_mode = os.environ.get("SWARMAI_MODE", "daemon")
            if run_mode == "hive":
                hint = (
                    "IAM instance role lacks bedrock:InvokeModel permission. "
                    "Add it to the role's policy, or check that Bedrock model access "
                    "is enabled in this region via the AWS Console."
                )
            else:
                hint = "Model access not enabled in this region. Check Bedrock console."
            return _auth_error("Access denied by Bedrock.", "access_denied", hint)
        return _auth_error("Bedrock verification failed.", "unknown",
                           "Check AWS configuration and try again.")


@router.get("/auth-hint")
async def get_auth_hint():
    """Return hints about the local credential environment.

    Helps the frontend pick a sensible default auth method card
    and show real credential status when already configured.
    """
    # is_dir + glob are blocking FS I/O — probe the credential dirs off the event
    # loop in one worker thread (run_6ea3cb12), like the _probe_* calls below.
    def _probe_cred_dirs():
        return (
            Path.home().joinpath(".ada").is_dir(),
            Path.home().joinpath(".midway").is_dir(),
            bool(list(Path.home().joinpath(".aws/sso/cache").glob("*.json"))),
        )

    has_ada, has_midway, has_sso_cache = await asyncio.to_thread(_probe_cred_dirs)

    # Deployment context drives which sign-in methods the wizard shows first:
    #   internal → [ADA, SSO]   external → [AWS login, SSO]
    # Detection is ASYMMETRIC: ~/.ada or ~/.midway present = confident internal
    # (Amazon-only tools). Their ABSENCE only DEFAULTS to external — the frontend
    # offers a one-click "Amazon employee?" toggle for internal users on a fresh
    # machine that hasn't run mwinit/ada yet. Deliberately NOT keyed on ~/.toolbox
    # (a generic name non-Amazon tools use → false-positives, Gate-1 FIX-E).
    deployment_context = "internal" if (has_ada or has_midway) else "external"

    # detection_confidence: "high" iff a POSITIVE internal signal (~/.ada|~/.midway)
    # or an SSO cache was found — i.e. we detected something, not just defaulted.
    # "low" when we saw NO signal and fell back to external — the frontend uses
    # this to make the internal/external toggle discoverable for a pre-mwinit
    # Amazon employee on a fresh machine (F3).
    detection_confidence = (
        "high" if (has_ada or has_midway or has_sso_cache) else "low"
    )

    if has_ada:
        suggested = "ada"
    elif has_sso_cache:
        suggested = "sso"
    else:
        suggested = "sso"  # safest default (in both internal & external card sets)

    # Probe real credential details for display. Run OFF the event loop:
    # _probe_ada_details shells out (subprocess.run, timeout=5, up to 2×) and
    # _probe_aws_profiles does file IO — a slow/hung ada CLI would otherwise
    # block ALL backend requests for up to ~10s. Mirrors _probe_iam_instance_role
    # below, which already uses to_thread for the same reason.
    ada_details = await asyncio.to_thread(_probe_ada_details) if has_ada else None
    aws_profiles = await asyncio.to_thread(_probe_aws_profiles)  # config file IO, off-loop

    # Detect run mode so frontend can adjust auth UX
    run_mode = os.environ.get("SWARMAI_MODE", "daemon")

    # Hive (EC2) uses IAM instance role — no ADA or SSO needed.
    # Run in thread to avoid blocking the event loop (3 sync httpx calls, 1s timeout each).
    iam_details = None
    if run_mode == "hive":
        iam_details = await asyncio.to_thread(_probe_iam_instance_role)
        # On Hive, ALWAYS suggest iam_role even if IMDS probe fails —
        # it's the only valid auth method. Desktop methods are noise.
        suggested = "iam_role"
        ada_details = None
        aws_profiles = None
        # Hive's auth method is unambiguous (IAM instance role) — no toggle needed.
        detection_confidence = "high"

    return {
        "has_ada_dir": has_ada if run_mode != "hive" else False,
        "has_sso_cache": has_sso_cache if run_mode != "hive" else False,
        "deployment_context": deployment_context,
        "detection_confidence": detection_confidence,
        "suggested_method": suggested,
        "ada_details": ada_details,
        "aws_profiles": aws_profiles,
        "run_mode": run_mode,
        "iam_details": iam_details,
    }


def _probe_ada_details() -> dict | None:
    """Read ADA credential status from ada profile + credentials.

    Account/role come from ``ada profile print`` (the profile config).
    Key prefix + configured status come from ``~/.ada/credentials`` (the
    temporary STS tokens).  Previous implementation only read credentials,
    which never contains account_id or role_name — so the UI always showed
    empty placeholders.
    """
    import subprocess as _sp

    if not Path.home().joinpath(".ada").is_dir():
        return None

    details: dict = {}

    # 1. Read account/role from ada profile config (source of truth).
    #    Try "bedrock" profile first (standard for Bedrock API users),
    #    fall back to default profile if it doesn't exist.
    ada_bin = str(Path.home() / ".toolbox" / "bin" / "ada")
    for profile_args in (["--profile=bedrock"], []):
        try:
            result = _sp.run(
                [ada_bin, "profile", "print"] + profile_args,
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                for line in result.stdout.splitlines():
                    line = line.strip()
                    if line.startswith("Account:"):
                        details["account_id"] = line.split(":", 1)[1].strip()
                    elif line.startswith("Role:"):
                        details["role_name"] = line.split(":", 1)[1].strip()
                if details.get("account_id"):
                    break  # got what we need, skip fallback
        except (OSError, _sp.TimeoutExpired):
            pass

    # 2. Read key prefix from ~/.ada/credentials (temporary tokens)
    creds_path = Path.home() / ".ada" / "credentials"
    if creds_path.exists():
        try:
            for line in creds_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("["):
                    k, v = line.split("=", 1)
                    k, v = k.strip(), v.strip()
                    if k == "aws_access_key_id":
                        details["configured"] = True
                        details["key_prefix"] = v[:8] + "••••" if len(v) > 8 else "••••"
        except (OSError, UnicodeDecodeError):
            pass

    return details if details else None


def _probe_aws_profiles() -> list[str] | None:
    """List **real AWS SSO** profile names from ~/.aws/config.

    Only returns profiles that use ``sso_start_url`` or ``sso_session``
    — the markers of genuine IAM Identity Center configuration.  Profiles
    that use ``credential_process`` (e.g. Ada) are NOT SSO profiles and
    were previously reported as such, misleading the Settings UI.
    """
    config_path = Path.home() / ".aws" / "config"
    if not config_path.exists():
        return None
    try:
        profiles: list[str] = []
        current_profile: str | None = None
        is_sso = False
        for line in config_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("[profile ") or line.startswith("[default]"):
                # Flush previous profile
                if current_profile and is_sso:
                    profiles.append(current_profile)
                current_profile = line[9:-1] if line.startswith("[profile ") else "default"
                is_sso = False
            elif current_profile and ("sso_start_url" in line or "sso_session" in line):
                is_sso = True
        # Flush last profile
        if current_profile and is_sso:
            profiles.append(current_profile)
        return profiles[:10] if profiles else None
    except (OSError, UnicodeDecodeError):
        return None


def _probe_iam_instance_role() -> dict | None:
    """Probe EC2 instance metadata (IMDSv2) for IAM role and identity details.

    Returns a dict with account_id, region, instance_id, role_name when
    running on EC2 with an IAM instance role.  Returns None off-EC2.

    Timeout is aggressive (1s) since IMDS responds in <10ms on EC2 and
    is unreachable off-EC2.
    """
    try:
        import httpx as _httpx

        # IMDSv2: get session token
        token_resp = _httpx.put(
            "http://169.254.169.254/latest/api/token",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
            timeout=1.0,
        )
        if token_resp.status_code != 200:
            return None
        headers = {"X-aws-ec2-metadata-token": token_resp.text}

        details: dict = {}

        # Role name from security-credentials
        role_resp = _httpx.get(
            "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
            headers=headers, timeout=1.0,
        )
        if role_resp.status_code == 200 and role_resp.text.strip():
            details["role_name"] = role_resp.text.strip().splitlines()[0]
        else:
            return None  # No role = no IAM instance role

        # Instance identity document (account_id, region, instance_id)
        try:
            identity_resp = _httpx.get(
                "http://169.254.169.254/latest/dynamic/instance-identity/document",
                headers=headers, timeout=1.0,
            )
            if identity_resp.status_code == 200:
                import json as _json
                doc = _json.loads(identity_resp.text)
                details["account_id"] = doc.get("accountId")
                details["region"] = doc.get("region")
                details["instance_id"] = doc.get("instanceId")
        except Exception:
            pass  # identity doc is bonus info, role presence is sufficient

        return details
    except Exception as exc:  # noqa: BLE001
        # Degrade-OBSERVABLE. None means "this host has no IAM instance role", a
        # legitimate answer on any non-EC2 machine — so a genuine IMDS failure on a host
        # that DOES have a role is reported identically to a laptop. The inner handler
        # above stays silent on purpose: it only enriches with the identity doc, and role
        # presence has already been established by the time it runs.
        logger.debug("IAM instance-role probe failed, reporting no role: %s", exc)
        return None


@router.put("/onboarding-complete")
async def set_onboarding_complete():
    """Mark onboarding as complete. Called once when user finishes setup wizard."""
    settings = await db.app_settings.get("default")
    if settings:
        await db.app_settings.update("default", {"onboarding_complete": 1})
    else:
        await db.app_settings.put({"id": "default", "onboarding_complete": 1})
    return {"status": "ok"}


@router.delete("/onboarding-complete")
async def reset_onboarding():
    """Reset onboarding flag. Used by 'Re-run Setup Wizard' in Settings."""
    settings = await db.app_settings.get("default")
    if settings:
        await db.app_settings.update("default", {"onboarding_complete": 0})
    return {"status": "ok"}


@router.get("/resources", response_model=SystemResourcesResponse)
async def get_system_resources() -> SystemResourcesResponse:
    """Get system resource metrics: memory, spawn budget, per-process RSS.

    Designed for the frontend resource ring and diagnostics panel.
    Cheap to call — psutil reads are cached for 5s.
    """
    from core.resource_monitor import resource_monitor
    from core import session_registry

    mem = resource_monitor.system_memory()
    router_inst = session_registry.session_router
    _alive = router_inst.alive_count if router_inst else 0
    budget = resource_monitor.spawn_budget(alive_count=_alive)

    # Collect per-process metrics from alive SessionUnits
    processes: list[ProcessMetricsResponse] = []
    total_rss = 0.0
    if router_inst:
        for unit in router_inst.list_units():
            metrics = getattr(unit, "_last_metrics", None)
            if metrics:
                rss_mb = round(metrics.rss_bytes / (1024 * 1024), 1)
                total_rss += rss_mb
                processes.append(ProcessMetricsResponse(
                    pid=metrics.pid,
                    session_id=metrics.session_id,
                    rss_mb=rss_mb,
                    cpu_percent=metrics.cpu_percent,
                    num_threads=metrics.num_threads,
                    state=metrics.state,
                    uptime_seconds=metrics.uptime_seconds,
                ))

    return SystemResourcesResponse(
        memory=SystemMemoryResponse(
            total_mb=round(mem.total / (1024 * 1024), 1),
            available_mb=round(mem.available / (1024 * 1024), 1),
            used_mb=round(mem.used / (1024 * 1024), 1),
            percent_used=mem.percent_used,
            pressure_level=mem.pressure_level,
        ),
        spawn_budget=SpawnBudgetResponse(
            can_spawn=budget.can_spawn,
            reason=budget.reason,
            available_mb=budget.available_mb,
            estimated_cost_mb=budget.estimated_cost_mb,
            headroom_mb=budget.headroom_mb,
        ),
        processes=processes,
        total_subprocess_rss_mb=round(total_rss, 1),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/max-tabs", response_model=MaxTabsResponse)
async def get_max_tabs() -> MaxTabsResponse:
    """Get dynamic tab limit and current memory pressure level.

    Invalidates the memory cache first so the response reflects
    up-to-date system conditions.  On failure, returns a safe
    fallback of the floor (1 chat + 1 Swarm Out + 1 channel) with critical
    pressure; in a Feature Map replay's own backend, its fixed limit instead
    (``replay_max_tabs``), so the tab limit a replay sees never depends on the host
    (whether a session may start still follows real memory: spawn_budget).
    """
    from core.resource_monitor import ResourceMonitor, replay_max_tabs, resource_monitor
    try:
        resource_monitor.invalidate_cache()
        mem = resource_monitor.system_memory()
        max_tabs = resource_monitor.compute_max_tabs()
        return MaxTabsResponse(
            max_tabs=max_tabs,
            chat_max=max(1, max_tabs - 1),
            memory_pressure=mem.pressure_level,
        )
    except Exception:
        logger.exception("Failed to compute max tabs")
        floor = replay_max_tabs() or ResourceMonitor._MIN_TABS_FLOOR
        return MaxTabsResponse(max_tabs=floor, chat_max=floor - 1, memory_pressure="critical")


def _ledger_probe(resp, model_id: str) -> None:
    """The model probe's one-token call in the usage ledger (feature ``settings.model_probe``);
    never raises: accounting must not break the probe."""
    try:
        import json as _json
        from core import usage_accounting
        u = _json.loads(resp["body"].read()).get("usage") or {}
        usage = {"inputTokens": u.get("input_tokens"), "outputTokens": u.get("output_tokens"),
                 "cacheReadInputTokens": u.get("cache_read_input_tokens"),
                 "cacheWriteInputTokens": u.get("cache_creation_input_tokens")}
        usage_accounting.record_sync([usage_accounting.bedrock_row(usage, model=model_id, feature="settings.model_probe")])
    except Exception:  # noqa: BLE001
        logger.debug("usage ledger not written for the model probe", exc_info=True)


@router.get("/tokens/usage")
async def get_token_usage() -> dict:
    """Return token usage summary for TopBar display.

    Returns today and total billed token counts in millions (1 decimal: input, output,
    cache reads and cache writes together) plus cost in USD, and each kind on its own
    with the cache hit rate (cache reads over all input-side tokens; null with none).
    Zero external deps — reads from local SQLite.
    """
    import database

    summary = await database.db.get_token_usage_summary()

    def kinds(b: dict) -> dict:
        side = b["input"] + b["cache_read"] + b["cache_write"]
        return {**b, "cache_hit_rate": round(b["cache_read"] / side, 4) if side else None}

    return {
        "today_tokens_m": round(summary["today_tokens"] / 1_000_000, 1),
        "total_tokens_m": round(summary["total_tokens"] / 1_000_000, 1),
        "today_cost_usd": round(summary["today_cost_usd"], 2),
        "total_cost_usd": round(summary["total_cost_usd"], 2),
        "today": kinds(summary["today_breakdown"]),
        "total": kinds(summary["total_breakdown"]),
    }


@router.post("/reset-to-defaults", response_model=ResetToDefaultsResponse, dependencies=[Depends(person_only("resetting SwarmAI to its defaults"))])
async def reset_to_defaults() -> ResetToDefaultsResponse:
    """Reset application to default state and re-run initialization.
    
    This endpoint clears the initialization_complete flag and triggers
    full initialization, useful for recovering from configuration issues.
    
    Returns:
        ResetToDefaultsResponse with success status and optional error message.
    
    Validates: Requirements 4.1, 4.4, 4.5
    """
    logger.info("Reset to defaults endpoint called")
    
    result = await initialization_manager.reset_to_defaults()
    
    return ResetToDefaultsResponse(
        success=result["success"],
        error=result.get("error")
    )


@router.get("/services")
async def get_managed_services():
    """Get status of all managed subsidiary services (Slack bot, etc.)."""
    from core.service_manager import service_manager
    return {"services": service_manager.get_status()}


@router.post("/uninstall-cleanup", dependencies=[Depends(person_only("the uninstall cleanup"))])
async def uninstall_cleanup():
    """Clean up before the app is deleted: the legacy macOS scheduler plist (if any),
    the managed subsidiary services and the port file. Each step records what it did
    (the scheduler step: removed / not_installed / not_applicable off macOS; the port
    file: removed / already gone). Safe to call multiple times — idempotent.
    """
    results: dict[str, str] = {}

    # 1. The legacy launchd scheduler plist (macOS only; the scheduler runs in-process)
    try:
        from jobs.install_scheduler import uninstall as uninstall_scheduler
        results["scheduler_plist"] = uninstall_scheduler()
    except Exception as e:
        logger.error("Failed to remove scheduler plist: %s", e)
        results["scheduler_plist"] = "error"  # detail stays in the log, never to the client

    # 2. Stop managed services
    try:
        from core.service_manager import service_manager
        await service_manager.stop_all()
        results["services"] = "stopped"
    except Exception as e:
        logger.error("Failed to stop services: %s", e)
        results["services"] = "error"  # detail stays in the log, never to the client

    # 3. Remove port file — unlink is blocking FS I/O, off the loop (run_6ea3cb12).
    port_file = PORT_FILE

    def _remove_port_file() -> str:
        try:
            port_file.unlink()
            return "removed"
        except FileNotFoundError:
            return "already gone"

    try:
        results["port_file"] = await asyncio.to_thread(_remove_port_file)
    except Exception as e:
        logger.error("Failed to remove port file: %s", e)
        results["port_file"] = "error"

    logger.info("Uninstall cleanup completed: %s", results)
    return {"status": "cleaned", "details": results}


# ── Workspace Backup & Restore ────────────────────────────────────

class BackupConfigBody(BaseModel):
    """Request body for backup configuration."""
    repo_url: Optional[str] = None
    token: Optional[str] = None
    schedule: Optional[str] = None


def _get_backup_manager():
    """Lazy-init BackupManager singleton."""
    if not hasattr(_get_backup_manager, "_instance"):
        from core.backup_manager import BackupManager
        _get_backup_manager._instance = BackupManager()
    return _get_backup_manager._instance


_BACKUP_COOLDOWN_SECONDS = 300  # 5 minutes between backups
_last_backup_time: float = 0.0


@router.post("/backup", dependencies=[Depends(person_only("backing up (pushing) the workspace"))])
async def run_backup() -> dict:
    """Run an immediate workspace backup.

    Exports DB L2 tables, copies config, commits and pushes to GitHub.
    Rate-limited to once per 5 minutes to prevent abuse.
    """
    global _last_backup_time
    now = time.monotonic()
    elapsed = now - _last_backup_time
    if _last_backup_time > 0 and elapsed < _BACKUP_COOLDOWN_SECONDS:
        remaining = int(_BACKUP_COOLDOWN_SECONDS - elapsed)
        return {"status": "rate_limited", "retry_after_seconds": remaining}
    mgr = _get_backup_manager()
    result = await mgr.backup()
    _last_backup_time = time.monotonic()
    return result


@router.get("/backup/status")
async def backup_status() -> dict:
    """Return current backup status: last_backup, repo_url, schedule, enabled."""
    mgr = _get_backup_manager()
    return mgr.get_status()


@router.put("/backup/config", dependencies=[Depends(person_only("changing the backup settings"))])
async def backup_config(body: BackupConfigBody) -> dict:
    """Update backup configuration: repo_url, token, schedule."""
    mgr = _get_backup_manager()
    return mgr.configure(
        repo_url=body.repo_url,
        token=body.token,
        schedule=body.schedule,
    )


class RestoreBody(BaseModel):
    """Request body for restore."""
    repo_url: str
    token: Optional[str] = None


@router.post("/backup/restore", dependencies=[Depends(person_only("restoring the workspace from a backup"))])
async def restore_backup(body: RestoreBody):
    """Restore workspace from a backup repo. Returns SSE event stream.

    Each event: {"stage": "clone|config|db_import|schema_migrate|verify",
                 "progress": 0-100, "detail": "..."}
    """
    from starlette.responses import StreamingResponse

    mgr = _get_backup_manager()

    async def event_stream():
        async for event in mgr.restore(repo_url=body.repo_url, token=body.token):
            yield f"data: {_json.dumps(event)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ── Frontend log forwarding (observability) ──────────────────────
# The production webview console is not persisted anywhere — diagnosing UI
# issues required asking the user to open DevTools. This endpoint receives
# batched console errors/warnings + uncaught errors from the frontend and
# appends them to ~/.swarm-ai/logs/frontend.log so they can be grepped.

_FRONTEND_LOG_MAX_BYTES = 5 * 1024 * 1024  # 5MB cap (truncate-from-head on exceed)


class ClientLogEntry(BaseModel):
    """A single forwarded frontend log line."""
    level: str                      # "error" | "warn" | "log"
    message: str
    ts: Optional[str] = None        # ISO timestamp (frontend clock)
    source: Optional[str] = None    # "file:line:col" or component hint


class ClientLogBatch(BaseModel):
    """A batch of frontend log entries (flushed periodically)."""
    entries: list[ClientLogEntry]


@router.post("/client-logs")
async def ingest_client_logs(batch: ClientLogBatch) -> dict:
    """Append forwarded frontend console logs to ~/.swarm-ai/logs/frontend.log.

    Best-effort and defensive: never raises to the client, caps batch size,
    truncates the file from the head when it grows past the size cap.
    """
    try:
        # Line-building is cheap in-memory; do it on the loop.
        lines = []
        for e in batch.entries[:200]:  # cap per request
            ts = e.ts or datetime.now(timezone.utc).isoformat()
            msg = (e.message or "")[:4000]
            src = f" ({e.source})" if e.source else ""
            lines.append(f"{ts} [{e.level.upper()}]{src} {msg}")

        # All the FS I/O — mkdir + rotation (stat/read_bytes/write_bytes) + append
        # open/write — is blocking; run the whole write in ONE worker thread
        # (run_6ea3cb12), never on the event loop.
        def _rotate_and_append():
            log_path = get_app_data_dir() / "logs" / "frontend.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            # Size cap: keep the most recent half when the file exceeds the limit.
            try:
                if log_path.exists() and log_path.stat().st_size > _FRONTEND_LOG_MAX_BYTES:
                    tail = log_path.read_bytes()[-(_FRONTEND_LOG_MAX_BYTES // 2):]
                    log_path.write_bytes(tail)
            except OSError:
                pass  # rotation is best-effort
            if lines:
                with open(log_path, "a") as f:
                    f.write("\n".join(lines) + "\n")

        await asyncio.to_thread(_rotate_and_append)
        return {"status": "ok", "written": len(lines)}
    except Exception as exc:  # never break the client on a logging path
        logger.debug("client-logs ingest failed (non-fatal): %s", exc)
        return {"status": "error"}


@router.get("/foreign-uncommitted")
async def foreign_uncommitted(request: Request, repo: str):
    """Which files OTHER live sessions wrote in the git repository *repo* that git still
    reports as uncommitted (core.shared_checkout's facts): what the exec-time git shim asks
    before a discard (core/exec_guard, design 2026-12-16-approval-model-redesign §3.2).
    The caller's own session is left out. ``known: false`` when git could not tell.
    Read-only; an agent, a job or the person may ask (a caller with no key may not)."""
    from core import caller_identity, executors, shared_checkout
    caller = caller_identity.of_request(request)
    if caller.kind == "none" or caller.restricted:
        raise caller_identity.CallerRefused("reading other sessions' uncommitted files "
                                            "needs an owner caller key")
    if not repo or not os.path.isabs(repo) or not os.path.isdir(repo):
        return {"known": False, "found": []}

    def _read() -> dict:
        mine = None
        if caller.kind == "agent" and caller.id:
            for sid, ctx in shared_checkout._live_contexts():
                if sid == caller.id or ctx.get("sdk_session_id") == caller.id:
                    mine = ctx
                    break
        try:
            found = shared_checkout.sibling_uncommitted(repo, mine, strict=True)
        except shared_checkout.GitUnknown:
            return {"known": False, "found": []}
        return {"known": True,
                "found": [{"session": sid, "files": files} for sid, files in found]}

    return await executors.run_in("gate", _read)
