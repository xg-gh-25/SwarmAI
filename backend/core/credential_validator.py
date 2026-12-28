"""Pre-flight AWS credential validation with time-based caching.

This module provides the ``CredentialValidator`` class, which calls
STS ``GetCallerIdentity`` to verify that AWS credentials are valid before
the Claude Agent SDK attempts a Bedrock API call.  This catches expired or
missing credentials early with a clear, actionable error message instead of
relying on fragile string-pattern matching against SDK error text.

Key design decisions:

- **Cache TTL**: the tri-state ``check`` keeps a short cache (``_CHECK_CACHE_TTL``
  = 90s) of ONLY "valid", so a mid-session expiry surfaces fast and post-mwinit
  recovery is immediate. It avoids paying ~200 ms of STS latency on every request.
- **Async-compatible**: The synchronous ``boto3`` STS call is offloaded to
  the 'spawn' thread pool so it never blocks the event loop.
- **Graceful error handling**: ``ClientError``, ``NoCredentialsError``,
  ``BotoCoreError``, and any unexpected exceptions are caught and classified as
  "expired" or "unknown" rather than propagated.

Public API:

- ``CredentialValidator`` — Main class with ``check()`` and ``last_expired_reason``.

Usage::

    validator = CredentialValidator()
    if await validator.check("us-east-1") == "expired":
        # yield CREDENTIALS_EXPIRED SSE error
        ...
"""

import asyncio
import logging
import time
from typing import Literal

logger = logging.getLogger(__name__)

# Auth-class STS error codes that mean "credentials are definitively expired /
# invalid — the user must re-authenticate (mwinit -f / ada credentials update)".
# Anything NOT in this set (throttling, 5xx, network) is treated as "unknown"
# so a transient blip never falsely blocks a valid session (Gate-1 BLOCKER 1).
_STS_EXPIRED_CODES: frozenset[str] = frozenset(
    {
        "ExpiredToken",
        "ExpiredTokenException",
        "InvalidClientTokenId",
        "UnrecognizedClientException",
        "InvalidToken",
        "InvalidAccessKeyId",
        "SignatureDoesNotMatch",
    }
)
# Deliberately EXCLUDED: AccessDenied / AccessDeniedException. STS
# GetCallerIdentity can return AccessDenied for reasons unrelated to token
# expiry (an SCP / IAM boundary / VPC-endpoint policy denying sts:* while the
# principal still has valid Bedrock access). Mapping it to "expired" would
# FALSELY block a user whose credentials are fine for inference (Gate-2 H1).
# It falls through to "unknown" → fail-open → spawn proceeds.

# Tri-state credential status. "expired" is the ONLY value that blocks a spawn.
AuthStatus = Literal["valid", "expired", "unknown"]

# check() caches ONLY "valid" results, and for a SHORT window — so a mid-session
# expiry surfaces quickly (Gate-1 BLOCKER 2) and a post-mwinit recovery is
# immediate (expired/unknown are never cached → re-checked every call).
# Set ≥ the frontend /health poll interval (30s) so /health does at most ONE
# STS GetCallerIdentity per poll, not one every other poll (Gate-2 L1).
_CHECK_CACHE_TTL: int = 90
# check() holds an "unknown" (network / throttling) this long, doubling while it
# repeats, up to the max (F3, 2026-10-21: offline, the 10s readiness sampler
# built a new boto3 Session and called STS 606 times). Callers fail open on it.
_UNKNOWN_HOLD_S: float = 60.0
_UNKNOWN_HOLD_MAX_S: float = 300.0


def _sts_timeout_config():
    """botocore Config bounding an STS GetCallerIdentity — a HANG-GUARD (STEERING #2).

    STS runs on the dedicated cap=2 'spawn' pool (run_e76b3ea5). Without a timeout,
    botocore defaults to ~60s connect + ~60s read × retries — so a hung STS (network
    black-hole / dead endpoint) can pin BOTH spawn workers for ~2 min and block every
    cold-session TTFT preflight. This bounds a call that can otherwise NEVER finish;
    on timeout it raises a BotoCoreError → check() classifies it 'unknown' (fail-open),
    NOT a truncation of real work. 5s read is ample for a healthy STS (<300ms).

    ⚠️ ``max_attempts`` in botocore's default LEGACY retry mode is the number of
    RETRIES, so ``{"max_attempts": 1}`` = 1 retry = 2 TOTAL attempts. Worst-case hang
    is therefore ~2×(3+5)+backoff ≈ ~16s per call (still ≪ the ~120s default). The one
    retry is DELIBERATE: it absorbs a single transient blip so a momentary network hiccup
    doesn't flip auth to 'unknown' — cheap given check() is 90s-cached and the readiness
    sampler re-checks every 10s. If a strict single-attempt is ever wanted, use
    ``retries={"mode": "standard", "max_attempts": 1}`` (standard mode counts TOTAL tries).
    """
    from botocore.config import Config
    return Config(
        connect_timeout=3,
        read_timeout=5,
        retries={"max_attempts": 1},  # legacy mode: 1 RETRY → 2 total attempts (~16s cap)
    )


class CredentialValidator:
    """Cached STS-based credential validation.

    Calls ``sts:GetCallerIdentity`` to verify AWS credentials are valid. The
    tri-state ``check`` caches only "valid", for ``_CHECK_CACHE_TTL`` (90s).
    """

    def __init__(self) -> None:
        # check()'s short-lived cache. Only a "valid" status is ever stored here.
        self._check_cache_time: float = 0
        self._check_cache_status: AuthStatus | None = None
        # check(): the STS check in flight, shared by every caller
        self._inflight: "asyncio.Future[AuthStatus] | None" = None
        #: why the last check said "expired": "no_credentials" (nothing on this machine
        #: signs in at all) or "auth" (credentials that stopped working); None otherwise.
        #: The fix text differs: "connect an account" vs "sign in again".
        self.last_expired_reason: "str | None" = None
        # check(): an "unknown" is returned without STS until this monotonic time
        self._unknown_until: float = 0.0
        self._unknown_hold: float = _UNKNOWN_HOLD_S

    def _call_sts_typed(self, region: str) -> None:
        """STS GetCallerIdentity that PRESERVES the botocore exception type.

        Raises the original ``NoCredentialsError`` / ``ClientError`` /
        ``BotoCoreError`` so :meth:`check` can classify expired-vs-unknown. Runs on
        a thread.
        """
        import boto3

        # Fresh Session each call to pick up credentials written after startup.
        session = boto3.Session()
        sts = session.client("sts", region_name=region, config=_sts_timeout_config())
        sts.get_caller_identity()

    async def check(self, region: str) -> AuthStatus:
        """Tri-state credential check: ``valid`` | ``expired`` | ``unknown``.

        This is the credential signal the spawn pre-flight and ``/health``
        consume:

        - ``valid``   — STS GetCallerIdentity succeeded. Cached for
          :data:`_CHECK_CACHE_TTL` seconds.
        - ``expired`` — DEFINITIVE: ``NoCredentialsError`` or an auth-class
          ``ClientError`` code (:data:`_STS_EXPIRED_CODES`). The ONLY status
          that should block a spawn. NOT cached → re-checked every call so a
          post-``mwinit`` recovery is picked up immediately.
        - ``unknown`` — non-definitive (throttling, 5xx, network/endpoint
          error, or any unexpected exception). Callers FAIL OPEN on this —
          spawn proceeds exactly as today. NOT cached.

        Catch order matters: ``NoCredentialsError`` is a ``BotoCoreError``
        subclass, so it MUST be caught before the generic ``BotoCoreError``
        branch or "no credentials" would wrongly read as ``unknown``.
        """
        # Cache hit — only ever stores "valid".
        if (
            self._check_cache_status is not None
            and (time.monotonic() - self._check_cache_time) < _CHECK_CACHE_TTL
        ):
            return self._check_cache_status
        if time.monotonic() < self._unknown_until:
            return "unknown"   # held: no STS call, no new Session (_UNKNOWN_HOLD_S)

        # Single flight, shielded. Callers bound their wait (the readiness sampler
        # gives it 1s), and an STS call that runs the credential_process takes
        # 2-3s, longer under load. Cancelling the caller used to cancel the check
        # before it stored "valid": the cache never filled from the sampler (/health
        # auth stayed "unknown"), every cold spawn paid a full STS call (2.3s on
        # 10-22 00:59, 33s under load at 00:11), and each abandoned sampler call
        # still held one of the 2 'spawn' pool threads, queueing the spawn's own.
        # Now one check runs at a time, every caller awaits it, and a caller that
        # gives up leaves it to finish and fill the cache.
        task = self._inflight
        if task is None or task.done():
            task = asyncio.ensure_future(self._check_uncached(region))
            self._inflight = task
        return await asyncio.shield(task)

    async def _check_uncached(self, region: str) -> AuthStatus:
        """The STS call behind check() (one at a time: see check)."""
        from botocore.exceptions import (
            BotoCoreError,
            ClientError,
            NoCredentialsError,
        )

        try:
            # Dedicated 'spawn' pool (run_e76b3ea5): check() is the readiness
            # sampler's auth leg AND the cold-spawn preflight — it must not queue
            # behind slow git writers on the 'subprocess' pool (a ~100s index
            # rebuild would stall the sampler → stale readiness → false offline).
            from core import executors
            await executors.run_in("spawn", self._call_sts_typed, region)
            self._check_cache_status = "valid"
            self._check_cache_time = time.monotonic()
            self.last_expired_reason = None
            self._unknown_until, self._unknown_hold = 0.0, _UNKNOWN_HOLD_S
            return "valid"
        except NoCredentialsError:
            # Subclass of BotoCoreError — MUST precede the BotoCoreError branch.
            logger.warning("Credential check: no AWS credentials found → expired")
            self._invalidate_check_cache()
            self.last_expired_reason = "no_credentials"
            return "expired"
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            self._invalidate_check_cache()
            if code in _STS_EXPIRED_CODES:
                logger.warning(
                    "Credential check: auth-class STS error %s → expired", code
                )
                self.last_expired_reason = "auth"
                return "expired"
            logger.warning(
                "Credential check: non-auth STS error %s → unknown", code
            )
            return self._hold_unknown()
        except BotoCoreError as exc:
            # Network / endpoint / config error — NOT definitive. Fail open.
            logger.warning(
                "Credential check: botocore error %s → unknown",
                type(exc).__name__,
            )
            self._invalidate_check_cache()
            return self._hold_unknown()
        except Exception as exc:  # noqa: BLE001 — log type, never swallow silently
            logger.warning(
                "Credential check: unexpected %s → unknown",
                type(exc).__name__,
            )
            self._invalidate_check_cache()
            return self._hold_unknown()

    def _hold_unknown(self) -> AuthStatus:
        """Hold an "unknown" for the current hold time, then double it (max 5 min)."""
        self._unknown_until = time.monotonic() + self._unknown_hold
        self._unknown_hold = min(self._unknown_hold * 2, _UNKNOWN_HOLD_MAX_S)
        return "unknown"

    def _invalidate_check_cache(self) -> None:
        """Clear the short check() cache so the next call re-checks."""
        self._check_cache_time = 0
        self._check_cache_status = None
