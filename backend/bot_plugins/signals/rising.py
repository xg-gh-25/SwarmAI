"""The two lists of the External Signals page: the hottest repositories and models of the feeds that follow
them, without a model (``core.messages.heat`` orders them).

Public: ``repositories``, ``models``, ``REPOSITORY_KINDS``, ``MODEL_KINDS``.
"""
from __future__ import annotations

from typing import Callable, Hashable, Iterable
from urllib.parse import urlparse

from core.messages.heat import hottest_first
from core.messages.models import Message

REPOSITORY_KINDS = ("feed:github-rising", "feed:github-trending")
MODEL_KINDS = ("feed:hugging-face",)
LIST_ROWS = 8

#: what a Hugging Face address starts with when it is not a model's (`<owner>/<name>`)
_NOT_A_MODEL = frozenset({"papers", "datasets", "spaces", "blog", "collections", "posts", "learn", "docs"})


def _path(m: Message) -> list[str]:
    return [p.lower() for p in urlparse(m.url).path.split("/") if p]


def _once(items: Iterable[Message], key: Callable[[Message], Hashable]) -> list[Message]:
    first: dict[Hashable, Message] = {}
    for m in hottest_first(items):
        first.setdefault(key(m), m)
    return list(first.values())[:LIST_ROWS]


def _owner_and_name(m: Message) -> Hashable:
    """``owner/name`` of a repository or model, however its address goes on or is written."""
    path = _path(m)
    return tuple(path[:2]) if len(path) >= 2 else (m.url or m.external_id)


def repositories(items: Iterable[Message]) -> list[Message]:
    """The hottest repositories of the feeds that follow them, each once."""
    return _once((m for m in items if m.thread.source_kind in REPOSITORY_KINDS), _owner_and_name)


def _is_model(m: Message) -> bool:
    path = _path(m)
    return urlparse(m.url).hostname == "huggingface.co" and len(path) >= 1 and path[0] not in _NOT_A_MODEL


def models(items: Iterable[Message]) -> list[Message]:
    """The hottest models of the feeds that follow them, each once."""
    return _once((m for m in items if m.thread.source_kind in MODEL_KINDS and _is_model(m)), _owner_and_name)
