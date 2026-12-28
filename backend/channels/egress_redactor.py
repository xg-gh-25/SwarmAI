"""Egress content redaction for outbound channel messages.

Closes Phase-0 gap **G1**: before this module, outbound channel text (Slack
replies, error messages) reached the platform with **zero**
content redaction — only inbound filenames were sanitized (``_sanitize_filename``).
A credential or exfiltration URL produced by the agent (or echoed from an MCP
tool result) went out verbatim. That is exactly the C041 lesson (block leaks
structurally at the boundary, never rely on the model to self-censor).

:func:`redact_text` is the one-shot redaction for a complete string. Wired into
``OutboundMessage.__post_init__`` (channels/base.py) so **every** send site is covered at a
single chokepoint (STEERING #1: structural, not per-call-site; R25: no divergence between
"redacted" and "un-redacted" sends).

Design of the patterns (pre-mortem: "redactor over-matches legit content"),
which live in ``core.credential_patterns`` (shared with the chat tool rows):
the patterns target **known credential shapes** (AWS access-key ids, PEM
private-key headers, prefixed provider tokens ghp_/xoxb/AIza/sk-, bearer tokens,
bare JWTs, ``key=secret`` assignments) and URLs carrying embedded credentials —
NOT blanket high-entropy strings. A base64 blob or a git SHA in a code block is
left alone.

⚠️ **Scope honesty (this is a denylist, not a proof of completeness).** It
catches the common, distinctive secret shapes above; it does NOT catch every
possible secret (e.g. a bare 40-char AWS *secret* key with no assignment key and
no distinctive prefix is indistinguishable from any 40-char string and is left
alone to avoid mangling legitimate content). This layer is a strong structural
backstop, not a guarantee — it is one defense among several (the file-access
sandbox already prevents a non-owner from *reading* XG's secrets in the first
place; this stops the common *echo/exfil* shapes on the way out). Add a new
shape here when a real leak vector is identified; do not widen to blanket entropy
(that regressed to mangling code blocks in the pre-mortem).
"""

from __future__ import annotations

from core.credential_patterns import (  # noqa: F401  (re-exported: tscc + tests)
    _CREDENTIAL_PATTERNS,
    _PEM_FOOT,
    _PEM_HEAD,
    _REDACTED,
    _SECRET_ASSIGN,
    redact_credentials,
)


def redact_text(text: str) -> str:
    """One-shot egress redaction: credentials + exfiltration URLs.

    The single function wired at the ``OutboundMessage`` chokepoint. Idempotent
    and safe on empty/plain text (returns it unchanged).
    """
    if not text:
        return text
    text = redact_credentials(text)
    # A private-key header with no footer after it (a key cut short, or a stream that
    # ended inside one): everything from the header on is key material.
    last = None
    for last in _PEM_HEAD.finditer(text):
        pass
    if last is not None and _PEM_FOOT.search(text, last.end()) is None:
        text = text[:last.start()] + _REDACTED
    return text
