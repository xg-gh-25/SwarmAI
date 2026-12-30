"""The closed lists of what the publishing Bot says (docs/design/2026-12-29-publishing-bot.md,
"Codes"): each code with the names of its params. The page has a sentence for each; the
message to the person takes its sentence from ``say``.

Public: ``PROBLEMS``, ``PERSON_PROBLEMS``, ``REFUSALS``, ``RUN_REASONS``, ``WINDOW_ERRORS``, ``FINDINGS``,
``say``.
"""
from __future__ import annotations

from collections import defaultdict

#: what stops an upload. ``card_too_long`` has ``n`` and ``max`` only when one text is over its own
#: limit, not when the page as a whole is too full
PROBLEMS: dict[str, tuple[str, ...]] = {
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

#: what a route refuses a change with, beside the codes of a card that cannot be drawn
REFUSALS = (
    "not_found", "invalid", "bad_source", "state", "uploading", "edited", "problems", "has_reads", "no_pages",
    "claim_used", "too_many_topics", "busy", "not_here", "set_up", "not_set_up", "model_unreachable", "not_read",
    "files_gone", "draw_failed", "runtime_missing")

RUN_REASONS: dict[str, tuple[str, ...]] = {
    "score_low": ("score", "min", "why"), "check_failed": ("problems",), "no_material": (), "no_topic": (),
    "sources_dont_carry": ("why",), "bad_answer": ("step",), "session_failed": ("step", "detail"),
    "draw_failed": ("detail",), "runtime_missing": ("detail",), "interrupted": (), "has_note_today": (),
    "three_waiting": (),
}
WINDOW_ERRORS: dict[str, tuple[str, ...]] = {
    "no_chrome": (), "runtime_missing": ("detail",), "start_failed": ("detail",), "profile_in_use": (),
    "crashed": (), "page_changed": (), "closed_early": (), "not_here": (),
}
FINDINGS: dict[str, tuple[str, ...]] = {
    "better": ("group", "metric", "rate", "rest", "n", "n_rest"),
    "worse": ("group", "metric", "rate", "rest", "n", "n_rest"),
    "not_enough": ("group", "have", "need"), "asked": ("question", "n"), "next_note": (),
}

_SAID = {
    "en": {
        "ready": "Ready to look at: {title}", "look": "look at it", "none": "No note today: {why}",
        "score_low": "the review gave it {score}, {min} is needed", "check_failed": "it did not pass the checks",
        "no_material": "there is nothing to write from", "no_topic": "there is no topic to write about",
        "sources_dont_carry": "the sources do not carry the topic", "bad_answer": "the writing gave no usable answer",
        "session_failed": "the writing could not be finished", "draw_failed": "the pages could not be drawn",
        "runtime_missing": "what draws the pages could not be installed", "interrupted": "it was interrupted",
        "has_note_today": "there is one already", "three_waiting": "three finished notes are waiting for you",
    },
    "zh": {
        "ready": "写好了，等你看：{title}", "look": "去看看", "none": "今天没有笔记：{why}",
        "score_low": "审稿给了 {score} 分，要求 {min} 分", "check_failed": "没有通过检查",
        "no_material": "没有可用的素材", "no_topic": "没有可写的选题",
        "sources_dont_carry": "素材撑不起这个选题", "bad_answer": "写作没有给出可用的结果",
        "session_failed": "写作没有完成", "draw_failed": "图片没有画出来",
        "runtime_missing": "画图所需的组件没有装好", "interrupted": "中途被打断了",
        "has_note_today": "今天已经有一篇了", "three_waiting": "已有三篇写好的在等你",
    },
}


def say(language: str, code: str, /, **params) -> str:
    """The sentence of *code* for a message, in *language* (English for any but Chinese)."""
    texts = _SAID["zh" if str(language).lower().startswith("zh") else "en"]
    return texts.get(code, code).format_map(defaultdict(str, params))
