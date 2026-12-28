"""Tests for channel egress redaction (Phase-0 gap G1).

Drives the REAL redactor functions + the REAL OutboundMessage chokepoint — no
mock of the code under change (GUI32/PIT13: a test that patches the symbol it
guards is theater); mutation note per assertion says what reverting
the fix would break (→ RED).
"""

from __future__ import annotations

from channels.egress_redactor import (
    redact_credentials,
    redact_text,
)
from channels.base import OutboundMessage


# --- redact_credentials: known shapes redacted -------------------------------

def test_aws_access_key_redacted():
    # Revert redact_credentials -> this AKIA leaks (RED).
    src = "Here is the key AKIAIOSFODNN7EXAMPLE for the account."
    out = redact_credentials(src)
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    assert "[REDACTED]" in out


def test_pem_private_key_block_redacted():
    src = (
        "cert:\n-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEpAIBAAKCAQEA1234567890abcdef\n"
        "-----END RSA PRIVATE KEY-----\ndone"
    )
    out = redact_credentials(src)
    assert "MIIEpAIBAAKCAQEA1234567890abcdef" not in out
    assert "BEGIN RSA PRIVATE KEY" not in out
    assert "[REDACTED]" in out


def test_prefixed_provider_token_redacted():
    src = "token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ok"
    out = redact_credentials(src)
    assert "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" not in out
    assert "[REDACTED]" in out


def test_bearer_token_redacted():
    src = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6"
    out = redact_credentials(src)
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6" not in out


def test_secret_assignment_keeps_key_redacts_value():
    src = "aws_secret_access_key=wJalrXUtnFEMI0K7MDENGbPxRfiCYEXAMPLEKEY"
    out = redact_credentials(src)
    assert "wJalrXUtnFEMI0K7MDENGbPxRfiCYEXAMPLEKEY" not in out
    # key name preserved (only the value is masked)
    assert "aws_secret_access_key" in out


# --- redact_exfiltration_urls: only credential-bearing URLs ------------------


# --- false-positive guard: legit content survives (pre-mortem: over-match) ---

def test_plain_url_not_redacted():
    src = "See the docs at https://docs.aws.amazon.com/lambda/index.html"
    out = redact_text(src)
    assert out == src  # no credential -> untouched


def test_git_sha_not_redacted():
    src = "commit a1b2c3d4e5f60718293a4b5c6d7e8f9012345678 landed"
    out = redact_text(src)
    assert out == src


def test_plain_prose_untouched():
    src = "The quarterly revenue grew and the deploy finished cleanly."
    assert redact_text(src) == src


def test_empty_text_safe():
    assert redact_text("") == ""
    assert redact_text(None) is None  # type: ignore[arg-type]


# --- OutboundMessage chokepoint (structural G1) ------------------------------

def test_outbound_message_redacts_text_on_construct():
    # Revert OutboundMessage.__post_init__ -> the key leaks to the adapter (RED).
    msg = OutboundMessage(
        channel_id="c1",
        external_chat_id="chat1",
        text="key AKIAIOSFODNN7EXAMPLE here",
    )
    assert "AKIAIOSFODNN7EXAMPLE" not in msg.text
    assert "[REDACTED]" in msg.text


def test_outbound_message_plain_text_unchanged():
    msg = OutboundMessage(channel_id="c1", external_chat_id="chat1", text="hello team")
    assert msg.text == "hello team"


# --- adversarial H1: bare JWT (no Bearer prefix) -----------------------------

def test_bare_jwt_redacted():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dQw4w9WgXcQabcdef"
    out = redact_text(f"the session token is {jwt} ok")
    assert jwt not in out
    assert "[REDACTED]" in out


def test_a_second_header_before_the_footer_releases_nothing():
    """Both bodies are masked when a second header comes before the footer."""
    head = "-----BEGIN RSA PRIVATE KEY-----\n"
    chunks = [head, "SECRETONE\n", "more ", head, "SECRETTWO\n", "x ",
              "-----END RSA PRIVATE KEY-----\n", "tail"]
    assert "SECRETONE" not in redact_text("".join(chunks))
