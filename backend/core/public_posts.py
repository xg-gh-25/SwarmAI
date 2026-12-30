"""What is posted to a public repository on GitHub is read by the push scan's rules first.

SHIP scans every commit before it is pushed to a public repository; a release note, an issue, a
pull request, a comment or a discussion goes straight to GitHub, and cannot be taken back. Two
callers check such a text before it is sent: the ``gh`` wrapper on an agent's call
(``core.exec_guard``, the real arguments and directory) and the GitHub Bot on its own replies
(``bot_plugins/github/source.py``). The rules are ``core/exposure_rules.py`` ``term_rules``: the
built-in line rules, the person's word list and the internal toolkit's.

- ``findings(texts)``: ``<part> line <n>: <rule>`` for each line that breaks a rule, never the
  matched text. A word list that is there but unreadable is a finding (the push scan stops for
  it too); a missing one is not (every ordinary user).
- ``sent_by_gh(args)``: the texts a ``gh`` call sends, and what of them could not be read.
  Covered: ``release create|edit``, ``issue create|edit|comment``, ``pr
  create|edit|comment|review``, ``api`` with a writing method, a GraphQL mutation. A text comes
  as an argument, from a file or on stdin, which is read and rewound: the wrapper puts a pipe
  in a file first (``exec_shims._KEEP_STDIN``), so gh reads all of it again.
- ``goes_public(args, ask)``: asked only after a finding, since it calls GitHub. A repository
  GitHub says is private or internal is exempt; anything else, no answer included, is public.

It catches an honest mistake and is no boundary: a spelling nobody writes by accident is not
read.

Public: ``findings``, ``sent_by_gh``, ``goes_public``.
"""
from __future__ import annotations

import json
import os
import re
import stat
from typing import Any, Callable, Iterable, Iterator, Optional

from core import exposure_rules

_POSTS = {"release": ("create", "edit"), "issue": ("create", "edit", "comment"),
          "pr": ("create", "edit", "comment", "review")}
_TEXT_OPTS = ("--title", "-t", "--body", "-b", "--notes", "-n")
_FILE_OPTS = ("--body-file", "--notes-file", "-F")
_REPO_OPTS = ("--repo", "-R")
_FIELD_OPTS = ("--field", "-F")          # `@file` is that file, `@-` is stdin
_THREAD_URL = re.compile(r"https?://([^/]+/[^/]+/[^/]+)/(?:issues|pull|discussions)/\d+")
#: a string literal's escapes in a GraphQL document (not ``\"``: a quote in a text would then
#: read as one of the document's own)
_ESCAPE = re.compile(r'\\(?:u([0-9a-fA-F]{4})|([nrt\\/]))')
_PLAIN = {"n": "\n", "r": "\n", "t": "\t"}
#: a node id written into a GraphQL document (``discussionId: "D_…"``), a variable that is one
_INLINE_ID = re.compile(r'[a-z](?<!clientMutation)Id\s*:\s*"([^"\\]+)"')
_ID_VARIABLE = re.compile(r"\$(\w+)\s*:\s*\[?ID\b")


def call_words() -> "list[tuple[str, ...]]":
    """The words of an issue or pull request call that sends a text, for the ``gh`` wrapper's
    look (``exec_shims._word_looks``, which looks at every release and every ``api`` write)."""
    return [(noun, verb, opt) for noun in ("issue", "pr") for verb in _POSTS[noun]
            for opt in ("--title", "-t", "--body", "-b", "-F")]


def _terms() -> list:
    from config import get_app_data_dir
    from core.internal_toolkit import toolkit_dir
    return [*exposure_rules.load_terms(exposure_rules.terms_path(get_app_data_dir()), False),
            *exposure_rules.load_terms(toolkit_dir() / exposure_rules.TOOLKIT_TERMS, False,
                                       "toolkit-terms")]


def findings(texts: "Iterable[tuple[str, str]]") -> "list[str]":
    """Module doc. [] when nothing is sent, with no word list read."""
    texts = [(part, text) for part, text in texts if text.strip()]
    if not texts:
        return []
    try:
        terms = _terms()
    except exposure_rules.TermsError as exc:
        return [str(exc)]
    # a JSON key or a field name may hold the name itself: then only the option is said
    return [f"{re.split('[ .]', part)[0] if exposure_rules.term_rules(part, terms) else part} line {n}: {rule}"
            for part, text in texts for n, line in enumerate(text.split("\n"), 1)
            for rule in exposure_rules.term_rules(line, terms)]


# ── a gh call ────────────────────────────────────────────────────────────────

def _options(api: bool) -> "frozenset[str]":
    """The options of a covered call that take a value (``-f`` is a field of ``api``, but
    ``pr create``'s ``--fill``)."""
    from core.security_hooks import _GH_VALUE_OPTS
    return _GH_VALUE_OPTS if api else frozenset((*_TEXT_OPTS, *_FILE_OPTS, *_REPO_OPTS))


def _words(args: "list[str]", api: bool = False) -> "list[str]":
    """The words of the call that are no option, padded to two."""
    from core.security_hooks import _positional
    return [*_positional(args, _options(api)), "", ""]


def _given(args: "list[str]", api: bool, wanted: "tuple[str, ...]") -> "list[tuple[str, str]]":
    """(option, value) of each *wanted* option: ``--o v``, ``--o=v``, ``-o v``, ``-ov``."""
    out, rest = [], iter(args)
    for t in rest:
        for o in _options(api):
            if t == o:
                out.append((o, next(rest, "")))
            elif t.startswith(o + "="):
                out.append((o, t[len(o) + 1:]))
            elif len(o) == 2 and t.startswith(o):
                out.append((o, t[2:]))
            else:
                continue
            break
    return [(o, v) for o, v in out if o in wanted]


def _read(path: str) -> Optional[str]:
    """The text of the file *path*, or of stdin (put back where it was); None when it cannot
    be read: missing, binary, or a pipe, which is read only once and is gh's."""
    stdin = path in ("-", "/dev/stdin")
    try:
        if not stat.S_ISREG((os.fstat(0) if stdin else os.stat(path)).st_mode):
            return None
        at = os.lseek(0, 0, os.SEEK_CUR) if stdin else 0
        with open(0 if stdin else path, "rb", closefd=not stdin) as f:
            data = f.read()
        if stdin:
            os.lseek(0, at, os.SEEK_SET)
    except (OSError, ValueError):
        return None
    return None if b"\0" in data[:exposure_rules.BINARY_PROBE] else data.decode("utf-8", "replace")


def _strings(value: Any, name: str) -> "Iterator[tuple[str, str]]":
    """Every string in a JSON *value*, with where it is."""
    if isinstance(value, str):
        yield name, value
    elif isinstance(value, (dict, list)):
        for k, v in value.items() if isinstance(value, dict) else enumerate(value):
            yield from _strings(v, f"{name}.{k}")


def _api_texts(args: "list[str]") -> "tuple[list[tuple[str, str]], list[str]]":
    """``gh api``'s fields and body, each string of a JSON body on its own."""
    texts, unread = [], []
    for opt, field in _given(args, True, ("--raw-field", "-f", *_FIELD_OPTS)):
        name, _eq, value = field.partition("=")
        if opt in _FIELD_OPTS and value.startswith("@"):
            value = _read(value[1:])
        if value is None:
            unread.append(f"{opt} {name}")
        else:
            texts.append((f"{opt} {name}", value))
    for opt, path in _given(args, True, ("--input",)):
        body = _read(path)
        if body is None:
            unread.append(opt)
            continue
        try:
            texts += _strings(json.loads(body), opt)
        except ValueError:
            texts.append((opt, body))
    return texts, unread


def _is_query(part: str) -> bool:
    return part.endswith((" query", ".query"))


def sent_by_gh(args: "list[str]") -> "tuple[list[tuple[str, str]], list[str]]":
    """Module doc: ``([(part, text)], [part that could not be read])`` of ``gh <args>``."""
    words = _words(args)
    if words[1] in _POSTS.get(words[0], ()):
        texts, unread = _given(args, False, _TEXT_OPTS), []
        for opt, path in _given(args, False, _FILE_OPTS):
            text = _read(path)
            if text is None:
                unread.append(opt)
            else:
                texts.append((opt, text))
        return texts, unread
    if words[0] != "api":
        return [], []
    if [v.upper() for _o, v in _given(args, True, ("--method", "-X"))][-1:] == ["GET"]:
        return [], []
    texts, unread = _api_texts(args)
    if not _graphql(args):
        return texts, unread
    if any(_is_query(p) for p, _t in texts) and not any(_is_query(p) and "mutation" in t for p, t in texts):
        return [], []                                        # it only reads
    return [(p, _ESCAPE.sub(lambda m: chr(int(m[1], 16)) if m[1] else _PLAIN.get(m[2], m[2]), t)
             if _is_query(p) else t) for p, t in texts], unread


def _endpoint(args: "list[str]") -> str:
    from core.security_hooks import _api_path
    return _api_path(_words(args, True)[1])


def _graphql(args: "list[str]") -> bool:
    return _endpoint(args) == "graphql"


def _visibility_calls(args: "list[str]", texts: "list[tuple[str, str]]") -> "list[list[str]]":
    """The ``gh`` calls that say who can see what ``gh <args>`` writes to; [] when it names no
    repository gh can be asked about."""
    words = _words(args)
    if words[0] != "api":
        repo = [v for _o, v in _given(args, False, _REPO_OPTS)][-1:] or [os.environ.get("GH_REPO", "")]
        # the thread is the first word after the verb; a later URL is another option's value
        url = _THREAD_URL.match(words[2]) if words[1] != "create" else None
        slug = url[1] if url else repo[0]
        return [["gh", "repo", "view", *([slug] if slug else []), "--json", "visibility", "--jq", ".visibility"]]
    api = ["gh", "api", *(w for o, v in _given(args, True, ("--hostname",)) for w in (o, v))]
    if not _graphql(args):
        # as given, a full URL with its host: the same repository on the same server
        repo = re.match(r"(?:https?://[^/]+/(?:api/v3/)?|/)?repos/[^/?]+/[^/?]+", _words(args, True)[1])
        return [[*api, repo[0], "--jq", ".visibility"]] if repo else []
    query = "\n".join(t for p, t in texts if _is_query(p))
    names = _ID_VARIABLE.findall(query)
    ids = [t for p, t in texts if p.endswith("Id") or re.split("[ .]", p)[-1] in names]
    ids += _INLINE_ID.findall(query)
    seen = "repository{visibility}"
    return [[*api, "graphql", "--jq", ".. | .visibility? // empty", "-f", "query={nodes(ids:" + json.dumps(ids) + "){... on Repository{visibility} "
             f"... on RepositoryNode{{{seen}}} ... on DiscussionComment{{discussion{{{seen}}}}} "
             f"... on PullRequestReviewThread{{{seen}}}}}}}"]] if ids else []


def goes_public(args: "list[str]", texts: "list[tuple[str, str]]",
                ask: "Callable[[list[str]], Optional[str]]") -> bool:
    """Module doc. *ask* runs one ``gh`` call and gives its output, or None."""
    said = [set((ask(call) or "public").lower().split()) for call in _visibility_calls(args, texts)]
    return not said or any(not s <= {"private", "internal"} for s in said)
