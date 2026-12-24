"""A chat turn that cannot reach the model is told apart by the classifier CDF uses.

What is tested (every error text below was read off the bundled CLI against a local
server that refused, was closed, did not resolve, or answered as the thinking gateway):
- chat (the bare error result) and CDF (the session review's record of it) give each text
  the same kind; an error of another cause, and a reply that quotes one, give none;
- the orchestrator's error event for such a result: its own code, a plain message, the raw
  text as detail, terminal (a queued message is not sent again and again); any other error
  keeps its code, message and suggestion and carries no detail;
- the turn_outcome a reload reads keeps the raw text for these codes only;
- an SDK exception of a probe gets the same kinds.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from core import session_utils
from core.ingestion import unreachable
from core.turn_outcome import OutcomeRecorder
from tests.test_tool_call_leak_guard import _drive, _make_orchestrator, _make_result_message

REGION = ("API Error: 400 Access to Anthropic models is not allowed from unsupported countries, "
          "regions, or territories")
GATEWAY = ("API Error: 502 bedrock thinking gateway: upstream unreachable. This is a server-side issue, "
           "usually temporary — try again in a moment. If it persists, check your Amazon Bedrock service status.")
REFUSED = "API Error: Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)"
DNS = "API Error: Can't reach the API server — check your internet or DNS (ENOTFOUND)"
CREDENTIALS = ("API Error: Could not load AWS credentials · Could not load credentials from any providers. "
               "Check or refresh your AWS credentials and try again.")
KINDS = {REGION: "region", GATEWAY: "connection", REFUSED: "connection", DNS: "connection",
         CREDENTIALS: "credentials"}
OTHERS = (
    "API Error: 400 The scripted model refused this request.",
    "API Error: 502 Bad Gateway",
    "API Error: 503 Bedrock is unable to process your request",
    "API Error: 403 You don't have access to the model with the specified model ID.",
    "API Error: 429 Too many requests",
    "The log says: " + REGION,
    "ExpiredTokenException: the security token included in the request is expired",
    "",
)


@pytest.mark.parametrize("text", KINDS)
def test_chat_and_cdf_read_one_expression(text):
    assert unreachable.cli_unreachable(text) == KINDS[text]
    recorded = "RuntimeError: review failed: success: " + text
    assert unreachable.model_unreachable(recorded)
    assert unreachable.account_blocked(recorded) == ("" if KINDS[text] == "connection" else KINDS[text])
    # CDF still counts only what the review raised for an error result, never the bare text
    assert not unreachable.model_unreachable(text)


@pytest.mark.parametrize("text", OTHERS)
def test_another_error_is_none_of_them(text):
    assert unreachable.cli_unreachable(text) == ""
    assert not unreachable.model_unreachable("review failed: success: " + text)
    assert session_utils.sdk_error_code(text) not in session_utils.MODEL_BLOCKED_CODES.values()


def _error_round(text):
    return [AssistantMessage(content=[TextBlock(text=text)], model="<synthetic>"),
            ResultMessage(subtype="success", duration_ms=10, duration_api_ms=10, is_error=True, num_turns=1,
                          session_id="sdk-test", result=text, usage={"input_tokens": 1, "output_tokens": 0})]


@pytest.fixture(autouse=True)
def _no_usage_rows():
    with patch("core.usage_accounting.record_sync", lambda rows: None):
        yield


@pytest.mark.asyncio
@pytest.mark.parametrize("text", KINDS)
async def test_the_turns_error_is_plain_and_keeps_the_raw_text_apart(text):
    orch = _make_orchestrator()
    orch._parent._content_emitted = False
    events, raised = await _drive(orch, _error_round(text))
    assert raised is None
    (error,) = [e for e in events if e.get("type") == "error"]
    assert error["code"] == session_utils.MODEL_BLOCKED_CODES[KINDS[text]]
    assert "API Error" not in error["message"] and "API Error" not in error["suggested_action"]
    assert error["detail"].startswith(text[:60]) and error["terminal"] is True
    recorder = OutcomeRecorder()
    for event in events:
        recorder.note(event)
    block = recorder.block()
    assert (block["ended"], block["code"]) == ("error", error["code"])
    assert block["message"] == error["message"] and block["detail"] == error["detail"]


@pytest.mark.asyncio
async def test_any_other_error_is_what_it_was():
    text = OTHERS[0]
    orch = _make_orchestrator()
    orch._parent._content_emitted = False
    events, _raised = await _drive(orch, _error_round(text))
    (error,) = [e for e in events if e.get("type") == "error"]
    assert (error["code"], error["message"]) == ("SDK_ERROR", text)
    assert error["suggested_action"] == "Your conversation is saved. Send your message again to continue."
    assert "detail" not in error
    recorder = OutcomeRecorder()
    recorder.note(error)
    assert "detail" not in recorder.block()


@pytest.mark.asyncio
async def test_a_reply_that_quotes_the_refusal_is_a_reply():
    orch = _make_orchestrator()
    events, _raised = await _drive(
        orch, [AssistantMessage(content=[TextBlock(text=REGION)], model="m"), _make_result_message()])
    assert not [e for e in events if e.get("type") == "error"]


def _client_error(status: int, code: str, message: str):
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": code, "Message": message},
                        "ResponseMetadata": {"HTTPStatusCode": status}}, "Converse")


def test_a_probes_exception_has_the_same_kinds():
    from botocore.exceptions import EndpointConnectionError, NoCredentialsError
    region = _client_error(400, "ValidationException", REGION.removeprefix("API Error: 400 "))
    assert unreachable.unreachable_kind(region) == "region"
    assert unreachable.unreachable_kind(NoCredentialsError()) == "credentials"
    assert unreachable.unreachable_kind(EndpointConnectionError(endpoint_url="https://x")) == "connection"
    assert unreachable.unreachable_kind(_client_error(429, "ThrottlingException", "slow down")) == ""


@pytest.mark.parametrize("raised,answer", [
    (None, ""),
    (lambda: _client_error(400, "ValidationException", REGION), "region"),
    (lambda: _client_error(429, "ThrottlingException", "slow down"), ""),       # it answered
    (lambda: _client_error(404, "ResourceNotFoundException", "no such model"), ""),
    (lambda: _client_error(503, "ServiceUnavailableException", "later"), "connection"),
    (lambda: _client_error(403, "403", "Forbidden"), "connection"),             # a proxy's page
    (lambda: TimeoutError("read"), "connection"),
])
def test_what_a_probe_calls_reached(monkeypatch, raised, answer):
    from core import model_wait
    from jobs import bedrock
    calls = []

    def converse(**kwargs):
        calls.append(kwargs)
        if raised:
            raise raised()
        return {}
    monkeypatch.setattr(bedrock, "converse_with_retry", converse)
    monkeypatch.delenv("ANTHROPIC_BEDROCK_BASE_URL", raising=False)
    assert model_wait.probe_model() == answer
    assert calls[0]["inference_config"] == {"maxTokens": 1} and len(calls) == 1


@pytest.mark.parametrize("status,body,answer", [
    (200, "{}", ""), (403, '{"message": "no access"}', ""), (502, "bad gateway", "connection"),
    (400, '{"message": "%s"}' % REGION.removeprefix("API Error: 400 "), "region"),
])
def test_a_probe_asks_the_endpoint_the_cli_asks(monkeypatch, status, body, answer):
    """The person's own Bedrock endpoint (ANTHROPIC_BEDROCK_BASE_URL reaches the CLI)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from core import model_wait
    from jobs import bedrock
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            seen.append((self.path, self.headers.get("authorization")))
            self.send_response(status)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("ANTHROPIC_BEDROCK_BASE_URL", f"http://127.0.0.1:{server.server_port}/")
    monkeypatch.setattr(bedrock, "chat_api_key", lambda: "k")
    monkeypatch.setattr(bedrock, "converse_with_retry", lambda **_k: pytest.fail("asked elsewhere"))
    try:
        assert model_wait.probe_model() == answer
    finally:
        server.shutdown()
        server.server_close()
    ((path, authorization),) = seen
    assert path.startswith("/model/") and path.endswith("/invoke") and authorization == "Bearer k"
    assert model_wait.probe_model() == "connection", "nothing listens there any more"
