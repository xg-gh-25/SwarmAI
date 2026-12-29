"""Passwords, keys and email addresses in what a chat's model is given, for the "What
Swarm sees in this chat" panel (docs/design/2026-12-29-what-swarm-sees.md).

``scan`` says in which part and on which line each one stands; ``mask`` gives a part's text
with the value itself hidden, line for line the same, so the line a hit names is the line the
panel shows. No raw value ever leaves this module: every text and value it returns is masked.

The shapes are the ones every tool row on screen uses, none is defined here:
``core.credential_patterns``' and the name-anchored ones of ``core.tool_summarizer``
(``DB_PASSWORD=...``, ``--token ...``, ``X-Vault-Token: ...``). Those are broad, and here a
match also raises an alarm, so a value that is no secret is left as it is (``_is_secret``): a
name in code, a variable, a placeholder, a path, the name of a stored secret, prose.

Runs when the panel is opened, on what was already given; never on the send path. CPU-bound
over a whole prompt (some 20-60 ms): callers run it off the event loop.

Key public symbols: ``scan``, ``mask``, ``mask_words``.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from typing import Iterable, Iterator

from core.credential_patterns import (
    _COMMAND_AUTH_HEADER,
    _COMMAND_COOKIE,
    _COMMAND_PREFIXED,
    _CREDENTIAL_PATTERNS,
    _PEM_BLOCK,
    _PEM_HEAD,
    _SECRET_ASSIGN,
    _URL_CREDENTIAL,
    _USER_PASS,
    _url_credential_spans,
    IDENTIFIER_VALUE,
)
from core.tool_summarizer import _NAMED_SECRET, _SECRET_FLAG_ARG

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_REDACTED = "[REDACTED]"
#: the header of a private key and the lines of its body that follow
_PEM_CUT = re.compile(_PEM_HEAD.pattern + r"[^\n]*(?:\r?\n[ \t]*(?:[A-Za-z0-9+/=]*|(?:Proc-Type|DEK-Info): [^\n]*)(?=\r?\n|\Z))*+")


def _hidden(value: str) -> str:
    """*value* as it may be shown: its first two characters, and as many lines as it has."""
    lines = value.count("\n")
    return (f"{value[:2]}***" if len(value) > 2 and "\n" not in value[:2] else "***") + "\n***" * lines


#: a key that names a password: its value may be any word or number from six characters on
_PASSWORD_KEY = re.compile(r"(?i)(?:password|passwd|passphrase|pwd)['\"]?\s*[=:]\s*$")
#: ``pass`` counts at the end of a longer name (``DB_PASS``, ``dbPass``), not alone or in a word
#: (``PASS: tests``, ``bypass: ...``)
_PASS_WORD = re.compile(r"(?i:pass)['\"]?\s*[=:]\s*$")
_PASS_NAME = re.compile(r"(?:[_-](?i:pass)|[a-z]Pass)['\"]?\s*[=:]\s*$")
_PLACEHOLDERS = frozenset({"password", "passwd", "pass", "secret", "token"})
_PATH = re.compile(r"[~.]{0,2}/\S*|[a-z][a-z0-9+.-]*://\S*")
#: a file, by its extension: with digits in it only when it has a folder too
_FILE = re.compile(r"[A-Za-z_.~@-]+\.[a-z]{1,5}|[\w.~@-]+(?:/[\w.@-]+)+\.[a-z]{1,5}")

#: the ARN of a secret in AWS Secrets Manager: it names the secret and holds nothing of it. It
#: ends at ``=``, though a name may hold one: what stands behind that may be a value
_ARN = r"arn:aws[\w-]*:secretsmanager:[\w*-]*:[\d*]*:secret:[\w/+.@*-]+(?:(?<=-)\?{6})?"
_SECRET_ARN = re.compile(rf"\b{_ARN}")
#: what may follow a name and still hold nothing: the JSON key and version a task definition puts
#: there; then what closes it (a quote, a bracket, a table's ``|``, a tag, a written-out line
#: break) with a word of letters behind, or another ARN
_CLOSED = (r"(?::[A-Za-z_]+(?::(?:AWS[A-Z]+)?(?::(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})?)?)?)?"
           rf"(?:(?:\\[nrt]|</?[A-Za-z][A-Za-z0-9]*/?>|[|`'\")\]}}>*.,;])(?:{_ARN}|[A-Za-z]*))*[!?:]?")
_ONLY_CLOSED = re.compile(_CLOSED)
#: words as a name has them: letters, then digits, between ``_ - . + @`` (no digit in the middle)
_NAME_WORDS = r"[A-Za-z]*\d*(?:[_.+@-][A-Za-z]*\d*)*"
#: that name by itself (``team/db/orders-main-Ab3dEf``): folders of words, then ``-`` and the six
#: characters AWS adds. Base64 has no ``-`` and its URL form no ``/``: no such key has this shape
_SECRET_NAME = re.compile(rf"{_NAME_WORDS}(?:/{_NAME_WORDS})+-[A-Za-z0-9]{{6}}{_CLOSED}")
#: a key behind which that name may stand by itself: not ``token``, not ``password``
_NAMES_ONE = re.compile(r"(?i)(?:secret|credentials?)['\"]?[\s=:]*$")


def _is_open(value: str) -> bool:
    """*value* hides nothing: a variable or a template (``$X``, ``<token>``, ``{token}``), a word
    that stands for one, a value hidden already."""
    return not value or value[0] in "$<{`" or _REDACTED[:-1] in value or "***" in value or value.lower() in _PLACEHOLDERS


def _is_secret(value: str, *, password: bool = False) -> bool:
    """Whether *value*, found behind a name for a secret, is one: no variable, no path, no
    address, no prose. Behind any name but a *password*'s it must look like a key (letters and
    digits), or be twelve letters and more without a capital inside (``correcthorsebattery``,
    not ``newSessionToken``)."""
    if len(value) < 6 or not value.isascii() or _is_open(value) or _PATH.fullmatch(value):
        return False
    if not password and _FILE.fullmatch(value):
        return False
    if IDENTIFIER_VALUE.fullmatch(value) or (re.search(r"\s", value) and not re.search(r"\d", value)):
        return len(value) >= 12 and value.isalpha() and not re.search(r"[a-z][A-Z]", value)
    return password or bool(re.search(r"[A-Za-z]", value) and re.search(r"\d", value))


def _named(text: str) -> Iterator[tuple[int, int]]:
    """The values that stand behind a name (``DB_PASSWORD=``, ``--token``, ``Cookie:``)."""
    for m in _SECRET_ASSIGN.finditer(text):
        group = next(i for i in range(1, (m.re.groups or 0) + 1) if m.group(i))
        value = m.group(group)
        # quoted behind such a name: a secret, whatever it looks like, unless it is open
        if not _is_open(value) if group != m.re.groups else _is_secret(value, password=True):
            yield m.span(group)
    for m in _NAMED_SECRET.finditer(text):
        key, group = m.group("key"), "qv" if m.group("q") else "uv"
        if _PASS_WORD.search(key) and not _PASS_NAME.search(key):
            continue
        # in prose the value may end a sentence or a `code span`
        value = m.group(group) if m.group("q") else m.group(group).rstrip("`.,:)*]}")
        if _NAMES_ONE.search(key) and _SECRET_NAME.fullmatch(value):
            continue
        if _is_secret(value, password=bool(_PASSWORD_KEY.search(key) or _PASS_NAME.search(key))):
            yield m.start(group), m.start(group) + len(value)
    for m in _USER_PASS.finditer(text):
        a, b = _unquoted(text, *m.span(4 if m.group(2) else 6))
        value = text[a:b]
        if len(value) > 3 and not _is_open(value) and not _PATH.fullmatch(value) and not _FILE.fullmatch(value):
            yield a, b
    for m in _SECRET_FLAG_ARG.finditer(text):
        a, b = _unquoted(text, m.end(1), m.end())
        if _is_secret(text[a:b]) and not (_NAMES_ONE.search(m.group(1)) and _SECRET_NAME.fullmatch(text[a:b])):
            yield a, b
    for pattern in (_COMMAND_AUTH_HEADER, _COMMAND_COOKIE):
        for m in pattern.finditer(text):
            value = m.group(1).rstrip("'\" ")
            if _is_secret(value) and not re.search(r"\s\w+\s", value):
                yield m.start(1), m.start(1) + len(value)


def _unquoted(text: str, a: int, b: int) -> tuple[int, int]:
    return (a + 1, b - 1) if text[a:a + 1] in ("'", '"') else (a, b)


def _spans(text: str) -> list[tuple[int, int]]:
    """Where the secret values stand in *text*, sorted and disjoint: one secret can match a
    name and a shape of its own, and is still one."""
    found: list[tuple[int, int]] = []
    arns = [m.span() for m in _SECRET_ARN.finditer(text)]
    for a, b in _named(text):
        at = bisect_right(arns, (a, len(text))) - 1
        end = arns[at][1] if at >= 0 else 0
        # an ARN and nothing else; with anything put on to it the whole value counts, as ever
        if not (a < end and (b <= end or _ONLY_CLOSED.fullmatch(text, end, b))):
            found.append((a, b))
    whole_keys = 0                              # where the last whole private key ends
    for pattern in (*_CREDENTIAL_PATTERNS, _COMMAND_PREFIXED):
        for m in pattern.finditer(text):
            if pattern is _URL_CREDENTIAL:      # only the values in the link, not the link
                found += [(m.start() + a, m.start() + b) for a, b in _url_credential_spans(m.group(0))]
            else:
                found.append(m.span())
                if pattern is _PEM_BLOCK:
                    whole_keys = m.end()
    # a private key whose end was cut off: hidden as far as its lines go
    for m in _PEM_CUT.finditer(text, whole_keys):
        found.append(m.span())
    out: list[tuple[int, int]] = []
    for a, b in sorted(found):
        if out and a < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def mask(text: str) -> str:
    """*text* with every secret value hidden; the same lines."""
    out: list[str] = []
    last = 0
    for a, b in _spans(text):
        out += [text[last:a], _hidden(text[a:b])]
        last = b
    return "".join([*out, text[last:]]) if out else text


def mask_words(words: Iterable[str], text: str) -> list[str]:
    """*words* taken from *text*, without those that are part of a secret there: a word alone
    no longer says that it stood behind ``password:``."""
    shown, whole = mask(text).lower(), text.lower()
    return [mask(w) for w in words if w.lower() in shown or w.lower() not in whole]


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{_hidden(local)}@{domain}"


def scan(parts: Iterable[dict]) -> dict:
    """``{"secrets": [{part, line, value}], "secret_count", "emails": [...]}`` of *parts*
    (``core.prompt_parts``): every place a secret stands, how many different ones there are,
    and the different addresses."""
    secrets: list[dict] = []
    values: set[str] = set()
    emails: dict[str, None] = {}
    for p in parts:
        text = p.get("text") or ""
        for a, b in _spans(text):
            values.add(text[a:b])
            secrets.append({"part": p["id"], "line": text.count("\n", 0, a) + 1,
                            "value": _hidden(text[a:b]).split("\n")[0]})
        # an address in a link's "user:password@host" is that secret, not a person
        emails.update(dict.fromkeys(_EMAIL_RE.findall(mask(text))))
    return {"secrets": secrets, "secret_count": len(values),
            "emails": list(dict.fromkeys(_mask_email(e) for e in emails))}
