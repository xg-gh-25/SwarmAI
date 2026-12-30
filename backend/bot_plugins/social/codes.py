"""The closed lists of what the Social Bot says, and the sentences of its message to the person
(docs/design/2026-12-31-social-bot.md; the codes it shares with the publishing Bot's engine are
``bot_plugins/publishing/codes.py``). The page has a sentence for each code.

Public: ``PROBLEMS``, ``PERSON_PROBLEMS``, ``REFUSALS``, ``RUN_REASONS``, ``QUIET``, ``WINDOW_ERRORS``,
``FINDINGS``, ``say``.
"""
from __future__ import annotations

from collections import defaultdict

from bot_plugins.publishing import codes as engine

PROBLEMS = engine.PROBLEMS
PERSON_PROBLEMS = engine.PERSON_PROBLEMS
WINDOW_ERRORS = engine.WINDOW_ERRORS

#: what a route refuses a change with: ``window_off`` (the person has not turned the window on for this
#: channel), ``not_moved`` (what the Bot before kept is not moved yet), ``published`` (the post is out, or
#: a part of it), ``cannot_open`` (this computer opened no folder)
REFUSALS = (*engine.REFUSALS, "window_off", "not_moved", "published", "cannot_open")

#: why a run, or a channel in it, ended as it did. ``none_due``: no channel takes a post today;
#: ``not_today``: today is none of the channel's days; ``left_out``: the topic does not fit the channel; ``put_away``: the person put the topic away while it was
#: being written; ``published``, ``uploading``: its post there is out, or on its way
RUN_REASONS: "dict[str, tuple[str, ...]]" = {
    **engine.RUN_REASONS, "none_due": (), "no_channel": (), "not_today": (), "left_out": ("why",), "put_away": (),
    "published": (), "uploading": (), "model_unreachable": ()}
#: a day without a post for one of these is as the person set it up: no message
QUIET = frozenset({"none_due", "no_channel", "not_today", "has_note_today"})

#: comparisons of groups are not made any more; one the person decided about before stays readable
FINDINGS = {code: params for code, params in engine.FINDINGS.items() if code != "not_enough"}

_SAID = {
    "en": {"ready": "Ready to look at: {title}", "none": "No post today: {why}", "none_there": "No post: {why}",
           "question": "One question before I can write: {text}", "look": "look at it", "answer": "answer it",
           "name": "Social Bot", "three_waiting": "three finished posts are waiting for you",
           "none_due": "no channel takes a post today", "no_channel": "no channel is on",
           "not_today": "it is not one of its days", "left_out": "the topic does not fit there", "put_away": "you put the topic away meanwhile",
           "published": "its post is out already", "uploading": "its post is on its way out",
           "model_unreachable": "the model could not be reached"},
    "zh": {"ready": "写好了，等你看：{title}", "none": "今天没有内容：{why}", "none_there": "没有写成：{why}",
           "question": "写之前要问你一件事：{text}", "look": "去看看", "answer": "去回答",
           "name": "Social Bot", "three_waiting": "已有三篇写好的在等你",
           "none_due": "今天没有渠道要发", "no_channel": "没有打开任何渠道",
           "not_today": "今天不是它的发布日", "left_out": "这个选题不适合这里", "put_away": "你中途把选题收起来了",
           "published": "这一篇已经发布了", "uploading": "这一篇正在发布", "model_unreachable": "连不上模型"},
}


def say(language: str, code: str, /, **params) -> str:
    """The sentence of *code* for a message, in *language* (English for any but Chinese)."""
    text = _SAID["zh" if str(language).lower().startswith("zh") else "en"].get(code)
    return text.format_map(defaultdict(str, params)) if text else engine.say(language, code, **params)
