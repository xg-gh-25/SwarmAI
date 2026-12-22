"""Credential value shapes: the one authority shared by every display and egress path.

Dependency-free on purpose (the standard library only): ``core.tool_summarizer``
redacts tool rows with these patterns, and importing ``channels.egress_redactor``
from core would run ``channels/__init__`` and load the gateway, DB and session
stack. ``channels.egress_redactor`` re-exports everything here, so channel
egress (one-shot and streaming) and the chat tool rows match the same shapes.
The TSCC security scan reads ``_CREDENTIAL_PATTERNS`` + ``_SECRET_ASSIGN`` only
(not the ``-u user:pass`` shape). ``URL_CREDENTIAL_PARAMS`` / ``PRESIGN_PARAMS`` are
the one definition of the URL parameters that carry a credential (the ingestion
contracts import them).

- ``redact_credentials``  — replace every known shape with ``[REDACTED]``; with
  ``command_output=True`` (a command's stderr, a log line; never chat text) also the
  ``_COMMAND_*`` shapes, too broad for prose
- ``_CREDENTIAL_PATTERNS`` — whole-match shapes (AWS key id, AWS STS session token, PEM block (``_PemBlockShape``, linear), prefixed
  provider token, Bearer value, bare JWT), and the credential-bearing URL
  (``_URL_CREDENTIAL``: a URL is found and split in linear time; only its credential
  values are replaced, the rest of the URL stays readable)
- ``_SECRET_ASSIGN``      — ``key = value`` where the key names a secret; only the
  value (the group that matched: 1, 2 or 3) is masked
- ``_USER_PASS``          — basic-auth flag ``-u``/``--user user:pass``; only the
  password is masked (``_mask_user_pass``); a digits-only password is not a match,
  so ``docker -u 1000:1000`` is never touched

Targeted shapes, not blanket entropy: a base64 blob or a git SHA is left alone.
Add a shape here when a real leak vector is found; every consumer picks it up.
"""

from __future__ import annotations

import re
import sys
from typing import Final, Union
from urllib.parse import unquote_plus

# --- Credential shape patterns (targeted, not blanket-entropy) ---------------
# Each pattern matches a KNOWN secret shape. Ordered longest/most-specific first
# so a broad rule never eats a chunk a specific rule would have labeled better.

_REDACTED: Final[str] = "[REDACTED]"

# AWS access key id: AKIA/ASIA/AROA/AIDA + 16 uppercase-alnum.
_AWS_ACCESS_KEY: Final[re.Pattern] = re.compile(r"\b(?:AKIA|ASIA|AROA|AIDA)[0-9A-Z]{16}\b")

# PEM private-key block (multi-line): ``_PEM_BLOCK`` below, a linear shape.
# The header's words are bounded (``{0,40}``): a start costs a constant.
_PEM_HEAD: Final[re.Pattern] = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
_PEM_FOOT: Final[re.Pattern] = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")
_PEM_WHOLE: Final[re.Pattern] = re.compile(
    r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----.*?-----END [A-Z ]{0,40}PRIVATE KEY-----", re.DOTALL)

# GitHub / common provider tokens with distinctive prefixes. GitHub tokens always
# carry the ``_`` after ``gh[pousr]`` — without it ``gho`` matched path segments
# like ``ghost-blog-theme-starter``.
_PREFIXED_TOKEN: Final[re.Pattern] = re.compile(
    r"\b(?:gh[pousr]_|github_pat|xoxb|xoxp|xoxa|xoxr|sk-|pk-|AIza)[-_A-Za-z0-9]{16,}\b"
)

# Bearer / Authorization header value.
_BEARER: Final[re.Pattern] = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{12,}")

# Bare JWT (header.payload.signature) — matched even without a Bearer prefix,
# since JWTs are routinely echoed/logged standalone. Anchored on the ``eyJ``
# base64url header opener + two more dot-separated base64url segments.
_JWT: Final[re.Pattern] = re.compile(r"\beyJ[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\.[A-Za-z0-9_\-]{6,}\b")

# The names a ``key = value`` assignment masks the value of (regex fragments, ``[_-]``
# for either separator): the one list, read by ``_SECRET_ASSIGN`` here and by the
# streaming opener in ``channels.egress_redactor``. The AWS names cover every form a
# temporary credential set is printed in: the env / ini names (``AWS_SECRET_ACCESS_KEY``,
# ``AWS_SESSION_TOKEN``, legacy ``AWS_SECURITY_TOKEN``), the CLI flags
# (``--secret-access-key``, ``--session-token``) and the JSON keys of STS,
# ``aws configure export-credentials`` and credential helpers (``SecretAccessKey``,
# ``SessionToken``).
SECRET_ASSIGN_NAMES: Final[tuple[str, ...]] = (
    r"aws[_-]secret[_-]access[_-]key", r"secret[_-]access[_-]key", r"secretaccesskey",
    r"aws[_-]session[_-]token", r"session[_-]token", r"sessiontoken",
    r"aws[_-]security[_-]token", r"security[_-]token",
    r"secret[_-]key", r"api[_-]key", r"apikey", r"access[_-]token", r"auth[_-]token",
    r"password", r"passwd",
)
SECRET_ASSIGN_NAME_RE: Final[str] = "|".join(SECRET_ASSIGN_NAMES)

# ``key = value`` where the key names a secret — avoids matching arbitrary 40-char
# strings. A QUOTED value is a secret from 8 characters on, symbols included; an
# unquoted one from 12 of the base64ish class. The value is group 1 (in escaped quotes),
# group 2 (quoted) or group 3 (unquoted). The key may be a quoted JSON key (``"SecretAccessKey": "…"``), also one
# escaped inside a JSON string (``\"SecretAccessKey\":\"…\"``, a secret store's
# ``SecretString``): a backslash before a quote is allowed and is not part of the value.
def _assign_shape(name: str, unquoted: str = r"[A-Za-z0-9/+=_\-]{12,}") -> re.Pattern:
    """The ``key = value`` shape for the key regex *name*, an *unquoted* value matching the
    given regex."""
    return re.compile(
        r"(?i)" + name + r"\\?['\"]?\s*[=:]\s*"
        # escaped quotes (a JSON string inside a JSON string): the value ends at ``\"``
        r"(?:\\['\"]((?:[^\s'\"\\]|\\(?!['\"])){8,}+)\\['\"]"
        # plain quotes: a backslash escape (``\"`` too) is part of the value
        r"|['\"]((?:[^\s'\"\\]|\\\S){8,}+)['\"]"
        r"|['\"]?(" + unquoted + r")['\"]?)"
    )


_SECRET_ASSIGN: Final[re.Pattern] = _assign_shape(r"\b(?:" + SECRET_ASSIGN_NAME_RE + r")\b")

# --- Command output only (``redact_credentials(..., command_output=True)``) -----------
# What a command's stderr or a log line prints, too broad for chat text, where
# ``Token: CancellationTokenSource`` or ``secret: <a Kubernetes secret's name>`` is prose
# (and the streaming egress would hold back every chunk ending in "token"): any name that
# ends in the word ``token`` / ``secret`` (``token=``, ``refresh_token``, ``refreshToken``,
# ``CI_JOB_TOKEN``, ``API_TOKEN_2``, ``X-Vault-Token``, npm's ``:_authToken``,
# ``--github-api-token``), with
# any unquoted value of 8 characters or more up to a space, quote, ``;`` or ``,``
# (``hvs.…``, ``p@ss…``); the same names as a ``--flag value``; an ``Authorization:``
# header's value (any scheme but Bearer, which every mode masks, or none); a ``Cookie:`` /
# ``Set-Cookie:`` header's value; GitLab and npm tokens by their prefix. ``tokens``,
# ``max_tokens`` and ``--token-file`` are no such name: the word does not end there.
_COMMAND_NAME: Final[str] = (r"(?:\b(?:" + SECRET_ASSIGN_NAME_RE + r")\b"
                             r"|(?<![\w-])[\w-]*?(?:token|secret)(?:[_-]?\d+)?(?![\w-]))")
#: an unquoted value: 8 characters or more up to a space, quote, ``;`` or ``,``, its closing
#: bracket left (``(token=[REDACTED])``); one already ``[REDACTED]`` stays (a second pass
#: changes nothing)
_COMMAND_VALUE: Final[str] = r"(?!\[REDACTED\])[^\s'\";,]{7,}[^\s'\";,)\]}>]"
_COMMAND_ASSIGN: Final[re.Pattern] = _assign_shape(_COMMAND_NAME, _COMMAND_VALUE)
_COMMAND_FLAG: Final[re.Pattern] = re.compile(
    r"(?i)(?<![\w-])--(?:(?:" + SECRET_ASSIGN_NAME_RE + r")(?![\w-])"
    r"|[\w-]*?(?:token|secret)(?:[_-]?\d+)?(?![\w-]))"
    r"\s+(?:'([^\s']{8,})'|\"([^\s\"]{8,})\"|("
    + _COMMAND_VALUE + r"))")
_COMMAND_AUTH_HEADER: Final[re.Pattern] = re.compile(
    r"(?i)\b(?:proxy-)?authorization\s*:[ \t]*(?:(?:basic|token|digest|negotiate|ntlm|bearer)"
    r"[ \t]+)?([^\r\n]{8,})")
_COMMAND_COOKIE: Final[re.Pattern] = re.compile(r"(?i)\b(?:set-)?cookie\s*:[ \t]*([^\r\n]+)")
_COMMAND_PREFIXED: Final[re.Pattern] = re.compile(
    r"\b(?:(?:glpat|glptt|gldt)-[A-Za-z0-9_\-]{20,}|npm_[A-Za-z0-9]{36})\b")

#: an unquoted value that is code, not a secret: a name (letters, ``_`` and ``.``, no
#: digit, no other symbol anywhere, the call's or index's arguments included), optionally
#: called or indexed (``newSessionToken``, ``SecurityTokenProvider``,
#: ``create_session_token(user)``, ``os.environ[``), with the closers after it
#: (``PasswordHashString):``). ``redact_credentials(...,
#: keep_identifiers=True)`` leaves such a value: text the model reads and edits from.
#: A real key, secret or token holds a digit or ``/ + =``.
IDENTIFIER_VALUE: Final[re.Pattern] = re.compile(
    r"[A-Za-z_][A-Za-z_.]*+(?:[\[(][A-Za-z_.,'\"\s\[\]()]*+)?[)\]}:,]*+")

# AWS STS session token by its own shape, wherever it stands (bare, after a name no
# rule knows, as the ``Token`` of instance or container credentials): the token is
# base64 of a binary record whose first bytes are fixed, so it starts with one of these
# openers (``IQoJb3JpZ2lu`` = ``\x21\x0a\x09origin``, the current form; the ``FwoG`` /
# ``FQoG`` ``ZXIvYXdz`` = ``er/aws`` forms are older) and runs for hundreds of
# characters. No look-ahead and a possessive run: linear. The look-behind keeps a
# match from starting inside a longer base64 run (``=`` is only base64's end padding,
# so a token right after ``=`` is matched).
_AWS_SESSION_TOKEN: Final[re.Pattern] = re.compile(
    r"(?<![A-Za-z0-9/+])(?:IQoJb3JpZ2lu|AgoJb3JpZ2lu|FwoGZXIvYXdz|FQoGZXIvYXdz)[A-Za-z0-9/+=]{40,}+"
)

# --- URL credentials ----------------------------------------------------------
# The one definition of the URL parameters that carry a credential, read by every
# display and egress path here and by the ingestion contracts
# (``core.ingestion.contracts_v2`` imports both sets).
PRESIGN_PARAMS: Final[frozenset[str]] = frozenset(
    {"x-amz-signature", "x-amz-credential", "x-amz-security-token"})
URL_CREDENTIAL_PARAMS: Final[frozenset[str]] = frozenset({
    "token", "access_token", "access_key", "sig", "signature", "key", "api_key", "apikey",
    "auth", "password", "secret",
}) | PRESIGN_PARAMS

#: name shapes that mark a parameter as a credential beyond the exact names above
#: (``refresh_token``, ``client_secret``, ``private_token``, ``x-goog-signature``,
#: ``db_password``, ``stripe_key``): the redactors replace these values too, because the
#: rule they replaced redacted every URL carrying one listed name whole
_CREDENTIAL_NAME_WORDS: Final[tuple[str, ...]] = (
    "passw", "pwd", "signature", "credential")
#: words that mark a credential as a whole word of the name (split at ``_ - .`` and at
#: camelCase boundaries) or as its end: ``refresh_token``, ``accessToken``, ``clientSecret``
#: and ``csrftoken`` are; ``max_tokens``, ``maxTokens`` and ``tokenizer`` are not
_CREDENTIAL_WHOLE_WORDS: Final[frozenset[str]] = frozenset({"token", "secret"})
#: split points: ``_ - .``, a lower-case letter or digit before a capital (``accessToken``),
#: the last capital of an acronym before a word (``IDTokenHint``, ``APITokenValue``) and a
#: letter before a digit (``authToken2``)
_NAME_WORD_SPLIT: Final[re.Pattern] = re.compile(
    r"[_\-.]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])")
_CREDENTIAL_NAME_ENDS: Final[tuple[str, ...]] = (
    "_key", "-key", ".key", "apikey", "accesskey", "privatekey")


def is_url_credential_param(name: str) -> bool:
    """Whether a URL parameter named *name* (as written: percent-encoded, any case)
    carries a credential: a name in ``URL_CREDENTIAL_PARAMS``; one holding a word of
    ``_CREDENTIAL_NAME_WORDS`` or ending in ``_CREDENTIAL_NAME_ENDS``; or one where a word of
    ``_CREDENTIAL_WHOLE_WORDS`` (``token``, ``secret``) is a whole word of the name (split at
    ``_NAME_WORD_SPLIT``) or its end (``csrftoken``). A plural (``access_tokens``) is not
    matched: that keeps ``max_tokens`` and ``num_tokens`` readable."""
    raw = unquote_plus(name).strip()
    n = raw.lower()
    words = {w.lower() for w in _NAME_WORD_SPLIT.split(raw)}
    return (n in URL_CREDENTIAL_PARAMS or any(w in n for w in _CREDENTIAL_NAME_WORDS)
            or not _CREDENTIAL_WHOLE_WORDS.isdisjoint(words)
            or n.endswith(tuple(_CREDENTIAL_WHOLE_WORDS)) or n.endswith(_CREDENTIAL_NAME_ENDS))


# A URL: a scheme (ASCII, at most 32 characters) and ``://``, then the run of
# non-whitespace after it. Possessive and bounded where it can fail, so a failed start
# costs at most 34 steps and a match consumes its run: linear in the text (the regex
# this replaced was quadratic on one long URL: 32 KB took 2.4 s). No look-behind: a
# match never depends on the text before it, so a stream segment finds the same URLs
# as the whole text.
_URL_RUN: Final[re.Pattern] = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]{0,31}+://\S*+")
# ``name=value`` after any of ``? & ; #`` (query, fragment, ``;`` parameters, or a
# ``&name=`` glued into the authority or path); the value (group 2) stops at the next
# such separator, so a chain of parameters is read once. From the first credential
# value on, the rest of the URL is redacted (``_url_credential_spans``).
_URL_PARAM: Final[re.Pattern] = re.compile(r"[?&;#]([^?&;#=\"<>`]*+)=([^?&;#\"<>`]*+)")
#: a character no URL holds unencoded: the URL ended before it
_URL_ENDED: Final[re.Pattern] = re.compile(r"[\"<>`]")
#: a value that starts with one of these is empty: nothing to hide
_VALUE_END: Final[re.Pattern] = re.compile(r"[&#\"<>`]")
# what may follow a URL in prose: kept out of a value that ends the run
_TRAILING_PUNCT: Final[str] = ".,:;!?"


def _userinfo_spans(url: str, start: int) -> list[tuple[int, int]]:
    """The password of each ``user:password@`` in *url* after *start*: in the authority,
    in a URL nested in the query (``?next=https://u:p@h``) or in a path segment. Read per
    ``/``-separated segment, failing closed: from the segment's first ``:`` to its last
    ``@``, so every ``user:password@`` the rule this replaced matched (a user without
    ``/ @ :``, a password without ``/ @``) is inside the span, and a password holding
    ``# ? @ "`` is too; what sits between them (``pw@host?ref=me@x``) goes with it.
    One pass over the segments: linear."""
    spans: list[tuple[int, int]] = []
    pos, n = start, len(url)
    while pos < n:
        end = url.find("/", pos)
        end = n if end < 0 else end
        at = url.rfind("@", pos, end)
        if at > pos:
            colon = url.find(":", pos, at)
            if 0 <= colon < at - 1:
                spans.append((colon + 1, at))
        pos = end + 1
    return spans


def _url_credential_spans(url: str) -> list[tuple[int, int]]:
    """Where the credential values sit in *url* (one ``_URL_RUN`` match), sorted and
    disjoint: every userinfo password (``_userinfo_spans``), and everything from the value
    of the first parameter ``is_url_credential_param`` names to the end of the URL (less
    trailing prose punctuation). The split is done by hand rather than
    with ``urllib.parse.urlsplit``: its authority ends at the first ``?`` or ``#``, so a
    password holding one (``https://u:p#ss@h``) would not be found."""
    start = url.index("://") + 3
    spans = _userinfo_spans(url, start)
    for m in _URL_PARAM.finditer(url, start):
        if not is_url_credential_param(m.group(1)) or m.end(2) == m.start(2) == len(url):
            continue
        if m.start(2) < len(url) and not _VALUE_END.match(url, m.start(2)):
            # failing closed from the first credential value to the end of the URL: a
            # session id or an OAuth code in a parameter no name rule knows, next to it,
            # goes too (the rule this replaced redacted the whole rest of such a URL)
            # ... up to a character no URL may hold unencoded (RFC 3986: ``" < >`` and
            # the backtick), where the URL ended: a JSON string or a markup tag around it
            # keeps its closing quote
            end = _URL_ENDED.search(url, m.start(2))
            spans.append((m.start(2), end.start() if end else len(url)))
            break
    if not spans:
        return spans
    spans.sort()
    merged = [spans[0]]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    a, b = merged[-1]
    if b == len(url):
        # keep sentence punctuation and a ``)`` the URL did not open (``[x](https://…)``)
        unopened = max(0, url.count(")") - url.count("("))
        while b - 1 > a and (url[b - 1] in _TRAILING_PUNCT or (url[b - 1] == ")" and unopened)):
            unopened -= url[b - 1] == ")"
            b -= 1
        merged[-1] = (a, b)
    return merged


class _UrlCredentialShape:
    """The credential-bearing URL shape, with the methods its consumers use on a
    ``re.Pattern`` (``sub``, ``finditer``, ``findall``, ``search``). A match is a whole
    URL that carries a credential; ``sub(repl, text)`` replaces each span of
    ``_url_credential_spans`` with *repl* (a string): the scheme, host, path and the
    parameters before the first credential stay, so a reader still sees which link it
    was while the link no longer works."""

    def finditer(self, text: str, pos: int = 0, endpos: int = sys.maxsize):
        for m in _URL_RUN.finditer(text, pos, endpos):
            if _url_credential_spans(m.group(0)):
                yield m

    def search(self, text: str, pos: int = 0, endpos: int = sys.maxsize):
        return next(self.finditer(text, pos, endpos), None)

    def findall(self, text: str, pos: int = 0, endpos: int = sys.maxsize) -> list[str]:
        return [m.group(0) for m in self.finditer(text, pos, endpos)]

    def sub(self, repl: str, text: str) -> str:
        out: list[str] = []
        last = 0
        for m in _URL_RUN.finditer(text):
            url = m.group(0)
            spans = _url_credential_spans(url)
            if not spans:
                continue
            out.append(text[last:m.start()])
            cur = 0
            for a, b in sorted(spans):
                out.append(url[cur:a] + repl)
                cur = b
            out.append(url[cur:])
            last = m.end()
        if not out:
            return text
        out.append(text[last:])
        return "".join(out)


class _PemBlockShape:
    """A PEM private-key block, header to footer, with the ``re.Pattern`` methods its
    consumers use. One lazy regex from every header to the end of the text was
    quadratic on headers with no footer (80 KB of them took 2 s, on the synchronous
    egress path): here each header looks for its footer once, and a header with no
    footer after it means no later header has one either."""

    def finditer(self, text: str, pos: int = 0, endpos: int = sys.maxsize):
        endpos = min(endpos, len(text))
        while True:
            head = _PEM_HEAD.search(text, pos, endpos)
            if head is None:
                return
            foot = _PEM_FOOT.search(text, head.end(), endpos)
            if foot is None:
                return
            m = _PEM_WHOLE.match(text, head.start(), foot.end())
            if m is not None:       # always: the same header, then its first footer
                yield m
            pos = foot.end()

    def search(self, text: str, pos: int = 0, endpos: int = sys.maxsize):
        return next(self.finditer(text, pos, endpos), None)

    def findall(self, text: str, pos: int = 0, endpos: int = sys.maxsize) -> list[str]:
        return [m.group(0) for m in self.finditer(text, pos, endpos)]

    def sub(self, repl: str, text: str) -> str:
        out: list[str] = []
        last = 0
        for m in self.finditer(text):
            out.append(text[last:m.start()] + repl)
            last = m.end()
        if not out:
            return text
        out.append(text[last:])
        return "".join(out)


_PEM_BLOCK: Final[_PemBlockShape] = _PemBlockShape()

# URL carrying an embedded credential (``user:pass@`` for any scheme, or a parameter
# named in URL_CREDENTIAL_PARAMS): the password, and the URL from its first credential
# value on, are replaced; scheme, host, path and earlier parameters stay readable.
_URL_CREDENTIAL: Final[_UrlCredentialShape] = _UrlCredentialShape()

# HTTP basic-auth flag: ``-u user:pass``, ``-uuser:pass``, ``-su user:pass``,
# ``--user=user:pass``, ``--proxy-user user:pass``, ``--user "user:pass word"``,
# ``-u user:'pass'``. Anchored on the FLAG, not on a ``curl`` word: a command-word
# anchor sits arbitrarily far from the password (``$(curl …)``, ``ssh h "curl …"``,
# ``/usr/bin/curl``, line continuations), and connecting the two means parsing
# shell — every version of that leaked a new form. The flag shape is local and
# linear (bounded classes, no gap), and needs no streaming special case beyond the
# in-flight opener every shape gets. ``-U`` is curl's ``--proxy-user``. Not a match:
# a digits:digits pair (``docker -u 1000:1000``) and a value starting with ``/`` or
# ``~`` (``rsync -avu host:/srv/app/``); ``docker -u app:app`` shows
# ``app:[REDACTED]``, a harmless display false positive. Masked by
# ``_mask_user_pass``: the password only.
# Every run is BOUNDED and POSSESSIVE (``{1,128}+``, Python 3.11+). Unbounded, a
# flag-shaped start in a long colon-free run (``--user=`` repeated) reads the whole
# run at EVERY start — quadratic on the synchronous egress path (280 KB took 27 s).
# Bounded, each start costs a constant: a user name over 128 or a password over 256
# characters is not matched (no real basic-auth value is that long).
_FLAG_WS: Final[str] = r"(?:[^\S\n]{1,16}+(?:\\\n[^\S\n]{0,16}+)?|\\\n[^\S\n]{0,16}+)"
# Upper bound of a _USER_PASS match (flag + spacing + quoted user + value), used by
# the stream redactor to scan only a window around its emit point.
USER_PASS_MAX_LEN: Final[int] = 512
_USER_PASS: Final[re.Pattern] = re.compile(
    r"""(?<![\w-])((?:-[A-Za-z]{0,16}+(?<=[uU])""" + _FLAG_WS + r"""?"""
    r"""|-[uU](?=[^\s:'"()$]{1,128}+:)"""  # attached: -uadmin:pass
    r"""|--(?:proxy-)?user(?:""" + _FLAG_WS + r"""|=)))"""
    # uid:gid (both all digits) is not a credential: docker -u 1000:1000
    r"""(?!['"]?\d{1,12}+:\d{1,12}+(?:[\s'";|&)]|$))"""
    # the user part is never a ``$(...)`` / ``$VAR`` expression (docker -u $(id -u):$(id -g))
    # or a git revision (git log -u HEAD~1:file); a value is never a `command` substitution
    r"""(?:(['"])([^\s:'"()$~^]{1,128}+:)([^'"\n]{1,256}+)\2"""
    # a value starting with / or ~ is a remote path (rsync -avu host:/srv/app/), one
    # starting with $ is a variable reference; an unquoted value ends at a separator
    r"""|(['"]?[^\s:'"()$~^]{1,128}+['"]?:)(?![/~$`])('[^'\n]{0,256}+'|"[^"\n]{0,256}+"|[^\s'";|&)`]{1,256}+))"""
)


def _mask_user_pass(m: re.Match) -> str:
    """``-u user:pass`` → ``-u user:[REDACTED]`` (keeps any quotes)."""
    if m.group(2):  # the whole "user:pass" is quoted
        return m.group(1) + m.group(2) + m.group(3) + _REDACTED + m.group(2)
    return m.group(1) + m.group(5) + _REDACTED


_CREDENTIAL_PATTERNS: Final[tuple[Union[re.Pattern, _UrlCredentialShape, _PemBlockShape], ...]] = (
    _PEM_BLOCK,
    _AWS_ACCESS_KEY,
    _AWS_SESSION_TOKEN,
    _PREFIXED_TOKEN,
    _BEARER,
    _JWT,
    _URL_CREDENTIAL,
)


def _mask_group(m: re.Match) -> str:
    """*m* with only its value (the group that matched) replaced by ``[REDACTED]``."""
    g = next(i for i in range(1, (m.re.groups or 0) + 1) if m.group(i))
    whole, s, e = m.group(0), m.start(g) - m.start(), m.end(g) - m.start()
    return whole[:s] + _REDACTED + whole[e:]


def redact_credentials(text: str, *, keep_identifiers: bool = False,
                       command_output: bool = False) -> str:
    """Redact known credential shapes from *text*.

    Targets specific secret formats (AWS keys and session tokens, PEM blocks, prefixed provider
    tokens, bearer tokens, secret assignments, the credential values inside URLs,
    ``-u user:pass``) — NOT
    generic high-entropy strings, so legitimate base64/SHA content survives.

    *keep_identifiers*: an unquoted assignment value that is a name in code
    (``IDENTIFIER_VALUE``) is kept, for text the model reads (a tool's output).

    *command_output*: *text* is what a command printed (its stderr, a log line), never chat
    text: the command-output shapes are masked too (``_COMMAND_*``: every name ending in
    token or secret, its ``--flag value`` form, an Authorization scheme, a cookie header,
    GitLab and npm tokens).
    """
    if not text:
        return text
    for pat in _CREDENTIAL_PATTERNS:
        text = pat.sub(_REDACTED, text)
    if command_output:
        text = _COMMAND_PREFIXED.sub(_REDACTED, text)
        text = _COMMAND_AUTH_HEADER.sub(_mask_group, text)
        text = _COMMAND_COOKIE.sub(_mask_group, text)
        text = _COMMAND_FLAG.sub(_mask_group, text)

    # Secret assignments: keep the key name, redact only the value (group 1).
    def _mask_assign(m: re.Match) -> str:
        # by the value's own position: the same text may also occur in the key
        # (a value equal to its key name)
        g = next(i for i in (1, 2, 3) if m.group(i))
        if g == 3 and keep_identifiers and IDENTIFIER_VALUE.fullmatch(m.group(3)):
            return m.group(0)
        whole, s, e = m.group(0), m.start(g) - m.start(), m.end(g) - m.start()
        return whole[:s] + _REDACTED + whole[e:]

    text = (_COMMAND_ASSIGN if command_output else _SECRET_ASSIGN).sub(_mask_assign, text)
    # Basic auth on a curl / wget line: keep ``-u user:``, mask the password.
    text = _USER_PASS.sub(_mask_user_pass, text)
    return text
