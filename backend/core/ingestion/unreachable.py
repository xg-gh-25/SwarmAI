"""Whether a model call failed because the model could not be reached.

One judgment, read by every CDF lane that calls a model: the session review
(``s2_jobs`` / ``worker.S2JobExecutor``, ``s7_review._relations``, health check C2) and
the month-summary lane (``summary_lane.SummaryLane``), and by chat
(``session_utils.sdk_error_code``, ``core.model_wait``). Such a failure (credentials not
loaded, an endpoint not resolved or refusing the connection, a call refused for the
region it comes from) says nothing about the work: a lane postpones it instead of
counting it, a chat turn waits and continues. Any other error is a failure of the work
itself.

``model_unreachable`` reads the two shapes a failure reaches a lane in:

- **text** (an exception's text, or an error recorded on a job): only the Claude CLI's
  own error result, as the review raises it, counts (``_CLI_UNREACHABLE_RE``);
- **an exception** (the Bedrock SDK the summary lane calls through ``jobs.bedrock``): the
  exception or any error it was raised from is a credentials error
  (``llm.failure_reason``), an endpoint that could not be reached
  (``aws_account.endpoint_unreachable``), a refused connection (``ECONNREFUSED``), a
  botocore ``ClientError`` whose message (``aws_account.client_error_message``) is the
  region block, or a link whose text is the CLI's error result above. The SDK shapes are
  read through ``core.aws_account``: this module imports no AWS SDK itself
  (``tests/test_aws_account_integrity.py``).

``cli_unreachable`` reads the CLI's error result bare, as a chat turn gets it (the
``result`` text of an ``is_error`` result, never a reply's text), and names its kind
(``KINDS``); it is the same expression, without the review's prefix.
``unreachable_kind`` names the kind of an SDK exception (a probe of the model).

``account_blocked`` names, of the text forms, the two only the person can end (no
credentials, the region block): the session review's outage of that kind reaches the
person's sign-in item (``core.ingestion.status.review_blocked``); a network failure never
does.
"""
from __future__ import annotations

import errno
import re

# The CLI's own error result saying the model could not be reached: credentials it
# could not load ("API Error: Could not load AWS credentials"), an API server it could
# not reach ("API Error: Can't reach the API server ... (ENOTFOUND)") or connect to
# ("API Error: Connection refused ... (ECONNREFUSED)"), a call refused for the region it
# came from ("API Error: 400 Access to Anthropic models is not allowed from unsupported
# countries, regions, or territories": the egress region, not the work). Anchored on the
# start of the text the review raises for an error result (s7_review.sdk_runner:
# "review failed: <subtype>: <what the CLI said>", recorded with its exception type in
# front): what the model writes (a reply without structured output, raised as
# "reply missing: ...") can never match, so a quoted error never postpones a job.
# The two forms only the person can end are named groups (``account_blocked``): no
# credentials, and the region block. A network failure (ENOTFOUND, a refused
# connection, or the local thinking gateway that could not reach Bedrock for the CLI:
# core/bedrock_thinking_gateway "upstream unreachable") passes by itself or is the
# network's, not the person's account.
_CLI_ERROR = (
    r"API Error:\s*"
    r"(?:(?P<credentials>Could not load (?:AWS )?credentials)|Can['’]t reach the API server"
    r"|(?:\d{3} )?bedrock thinking gateway: upstream unreachable"
    r"|[^\n]{0,300}?\b(?:ENOTFOUND|ECONNREFUSED)\b"
    r"|(?P<region>(?:\d{3} )?Access to Anthropic models is not allowed from unsupported countries))")
_CLI_UNREACHABLE_RE = re.compile(
    r"(?:\w+: )?review failed: [^:\s]*: " + _CLI_ERROR, re.IGNORECASE)
_BARE_CLI_UNREACHABLE_RE = re.compile(r"\s*" + _CLI_ERROR, re.IGNORECASE)

#: why the model could not be reached: the call was refused for the country or region it
#: comes from, no credentials could be loaded, or nothing answered
KINDS = ("region", "credentials", "connection")

# The region block as the Bedrock API states it in a ClientError's message (Converse
# raises it as a ValidationException): the message comes from the service, not from a
# model reply, so it is matched anywhere in that message.
REGION_BLOCK = "access to anthropic models is not allowed from unsupported countries"


def model_unreachable(error: "str | BaseException | None") -> bool:
    """Whether *error* says the model could not be reached: credentials that could not
    be loaded, an endpoint that could not be resolved or refused the connection, a call
    refused for its region. *error* is text (an exception's text or a recorded error:
    only the CLI's own error result counts) or an exception (it, or any error it was
    raised from, in the SDK's form or as the CLI's error result). Such a failure says
    nothing about the work; any other error does."""
    if not error:
        return False
    if isinstance(error, str):
        return _CLI_UNREACHABLE_RE.match(error) is not None
    if not isinstance(error, BaseException):
        return False
    from .llm import failure_reason
    if failure_reason(error):
        return True
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if _exception_unreachable(current):
            return True
        current = current.__cause__ or current.__context__
    return False


def _exception_unreachable(exc: BaseException) -> bool:
    """Whether *exc* itself (not its chain) says the model could not be reached."""
    from core.aws_account import client_error_message, endpoint_unreachable
    if endpoint_unreachable(exc):
        return True
    if isinstance(exc, ConnectionRefusedError) or (
            isinstance(exc, OSError) and exc.errno == errno.ECONNREFUSED):
        return True
    message = client_error_message(exc)
    if message is not None and REGION_BLOCK in message.lower():
        return True
    return _CLI_UNREACHABLE_RE.match(str(exc)) is not None


def _kind(match: "re.Match[str] | None") -> str:
    if match is None:
        return ""
    return "credentials" if match.group("credentials") else "region" if match.group("region") else "connection"


def cli_unreachable(error: "str | None") -> str:
    """The kind (``KINDS``) of the CLI's own error result *error*, given bare ("API
    Error: ..."), or ``""`` when it says anything else. Only for text that is an error
    result: a reply that quotes such an error must never be passed here."""
    return _kind(_BARE_CLI_UNREACHABLE_RE.match(error)) if isinstance(error, str) else ""


def unreachable_kind(error: BaseException) -> str:
    """The kind (``KINDS``) of an SDK exception ``model_unreachable`` calls unreachable,
    or ``""`` for any other: what a probe of the model failed with (core/model_wait)."""
    if not model_unreachable(error):
        return ""
    from core.aws_account import client_error_message
    from .llm import failure_reason
    if failure_reason(error):
        return "credentials"
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if REGION_BLOCK in (client_error_message(current) or "").lower():
            return "region"
        current = current.__cause__ or current.__context__
    return "connection"


def account_blocked(error: "str | None") -> str:
    """Which of the unreachable forms only the person can end *error* is, as text (the
    CLI's own error result the session review records, read as ``model_unreachable``
    reads it): ``"credentials"`` (the CLI could not load AWS credentials), ``"region"``
    (Bedrock refused the call for the country or region it comes from), or ``""`` for
    any other error, a network failure (ENOTFOUND, a refused connection) included."""
    if not error or not isinstance(error, str):
        return ""
    kind = _kind(_CLI_UNREACHABLE_RE.match(error))
    return "" if kind == "connection" else kind
