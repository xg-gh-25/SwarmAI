"""The closed lists of what the Social Bot says (docs/design/2026-12-31-social-bot.md), each code with the names
of its params, and the sentences of its message to the person. The page has a sentence for each code.

Public: ``PROBLEMS``, ``PERSON_PROBLEMS``, ``REFUSALS``, ``RUN_REASONS``, ``QUIET``, ``WINDOW_ERRORS``,
``FINDINGS``, ``say``.
"""
from __future__ import annotations

from collections import defaultdict

#: what stops a post. ``card_too_long`` has ``n`` and ``max`` only when one text is over its own
#: limit, not when the page as a whole is too full
PROBLEMS: "dict[str, tuple[str, ...]]" = {
    "title_length": ("n", "min", "max"), "body_length": ("n", "min", "max"), "tags_count": ("n", "max"),
    "banned": ("word", "where", "card", "post"), "link": (), "contact": (), "number_unsourced": ("number",),
    "bad_source": ("ref",), "no_source": (), "card_invalid": ("card",), "card_too_long": ("card", "n", "max"),
    "glyph_missing": ("card",), "too_many_pages": ("n", "max"), "claim_used": ("title",), "no_pages": (),
    "posts_count": ("n", "max"), "post_length": ("post", "n", "max"),
}
#: the ones that also hold for a text the person typed: the platform's limits, what cannot
#: be drawn, and the banned words. The others are only asked of what a model wrote
PERSON_PROBLEMS = frozenset(PROBLEMS) - {
    "link", "contact", "number_unsourced", "bad_source", "no_source", "claim_used"}

#: what a route refuses a change with, beside the codes of a card that cannot be drawn. ``window_off``: the person
#: has not turned the window on for this channel; ``not_moved``: what the Bot before kept is not moved yet;
#: ``published``: the post is out, or a part of it; ``cannot_open``: this computer opened no folder
REFUSALS = (
    "not_found", "invalid", "bad_source", "state", "uploading", "edited", "problems", "has_reads", "no_pages",
    "claim_used", "too_many_topics", "busy", "not_here", "set_up", "not_set_up", "model_unreachable", "not_read",
    "files_gone", "draw_failed", "runtime_missing", "window_off", "not_moved", "published", "cannot_open")

#: why a run, or a channel in it, ended as it did. ``none_due``: no channel takes a post today; ``not_today``: today
#: is none of the channel's days; ``left_out``: the topic does not fit the channel; ``put_away``: the person put the
#: topic away while it was being written; ``yours_stands``: they sent or changed the post that was to be replaced,
#: so the new one was put away; ``published``, ``uploading``: its post there is out, or on its way
RUN_REASONS: "dict[str, tuple[str, ...]]" = {
    "score_low": ("score", "min", "why"), "check_failed": ("problems",), "no_material": (), "no_topic": (),
    "sources_dont_carry": ("why",), "bad_answer": ("step",), "session_failed": ("step", "detail"),
    "draw_failed": ("detail",), "runtime_missing": ("detail",), "interrupted": (), "has_note_today": (),
    "three_waiting": (), "none_due": (), "no_channel": (), "not_today": (), "left_out": ("why",), "put_away": (),
    "yours_stands": (),
    "published": (), "uploading": (), "model_unreachable": ()}
#: a day without a post for one of these is as the person set it up: no message
QUIET = frozenset({"none_due", "no_channel", "not_today", "has_note_today"})

WINDOW_ERRORS: "dict[str, tuple[str, ...]]" = {
    "no_chrome": (), "runtime_missing": ("detail",), "start_failed": ("detail",), "profile_in_use": (),
    "crashed": (), "page_changed": (), "closed_early": (), "not_here": (),
}
FINDINGS: "dict[str, tuple[str, ...]]" = {"asked": ("question", "n"), "next_note": ()}

_SAID = {
    "en": {
        "ready": "Ready to look at: {title}", "look": "look at it", "none": "No post today: {why}",
        "score_low": "the review gave it {score}, {min} is needed", "check_failed": "it did not pass the checks",
        "no_material": "there is nothing to write from", "no_topic": "there is no topic to write about",
        "sources_dont_carry": "the sources do not carry the topic", "bad_answer": "the writing gave no usable answer",
        "session_failed": "the writing could not be finished", "draw_failed": "the pages could not be drawn",
        "runtime_missing": "what draws the pages could not be installed", "interrupted": "it was interrupted",
        "has_note_today": "there is one already", "three_waiting": "three finished posts are waiting for you",
        "none_there": "No post: {why}", "question": "One question before I can write: {text}", "answer": "answer it",
        "name": "Social Bot", "none_due": "no channel takes a post today", "no_channel": "no channel is on",
        "not_today": "it is not one of its days", "left_out": "the topic does not fit there",
        "put_away": "you put the topic away meanwhile",
        "yours_stands": "you changed or sent the post that is there, so it stays", "published": "its post is out already",
        "uploading": "its post is on its way out", "model_unreachable": "the model could not be reached",
    },
    "zh": {
        "ready": "写好了，等你看：{title}", "look": "去看看", "none": "今天没有内容：{why}", "score_low": "审稿给了 {score} 分，要求 {min} 分",
        "check_failed": "没有通过检查", "no_material": "没有可用的素材", "no_topic": "没有可写的选题", "sources_dont_carry": "素材撑不起这个选题",
        "bad_answer": "写作没有给出可用的结果", "session_failed": "写作没有完成", "draw_failed": "图片没有画出来", "runtime_missing": "画图所需的组件没有装好",
        "interrupted": "中途被打断了", "has_note_today": "今天已经有一篇了", "three_waiting": "已有三篇写好的在等你", "none_there": "没有写成：{why}",
        "question": "写之前要问你一件事：{text}", "answer": "去回答", "name": "Social Bot", "none_due": "今天没有渠道要发", "no_channel": "没有打开任何渠道",
        "not_today": "今天不是它的发布日", "left_out": "这个选题不适合这里", "put_away": "你中途把选题收起来了", "yours_stands": "你改过或发过原来那篇，所以留着它", "published": "这一篇已经发布了",
        "uploading": "这一篇正在发布", "model_unreachable": "连不上模型",
    },
}


def say(language: str, code: str, /, **params) -> str:
    """The sentence of *code* for a message, in *language* (English for any but Chinese)."""
    texts = _SAID["zh" if str(language).lower().startswith("zh") else "en"]
    return texts.get(code, code).format_map(defaultdict(str, params))
