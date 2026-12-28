"""The sentences of a chat message (core/message_sentences).

Questions: is a sentence always whole and without Markdown; does one run over a line break;
what stands alone (a heading, a list item, a table row, a line of code); what is no
statement about where a chat stopped; which sentence holds the searched words, in Chinese,
in English and mixed, compared as the index compares; does a long message stay cheap.
"""
from __future__ import annotations

import json
import time

import pytest

from core.message_sentences import _all, first_statement, own_text, sentence_holding


def _sentences(text):
    return [p.text for p in _all(text)]


def test_only_what_was_said_is_read():
    blocks = [{"type": "thinking", "thinking": "secret"}, {"type": "text", "text": "One."},
              {"type": "tool_use", "name": "Bash", "summary": "Run pytest", "input": {"command": "pytest"}},
              {"type": "tool_result", "content": "passed"}, {"type": "turn_product", "path": "a.md"},
              {"type": "text", "text": "Two."}, {"type": "text", "text": "\n---\n*Stopped*"}]
    assert own_text(blocks) == own_text(json.dumps(blocks)) == "One.\n\nTwo."
    assert own_text("plain, not JSON") == "plain, not JSON"
    assert own_text("42") == "42"                          # an old plain message that is also JSON
    assert own_text(None) == own_text([]) == ""


def test_markdown_is_read_as_it_is_shown():
    text = ("## What changed\n\n> The **parser** reads `__init__` now, see [the doc](https://e.org/a_(b).md).\n\n"
            "1. first\n- [x] second, *done*\n\n| a | b |\n|---|:-:|\n| 1 | 2 |\n\n---\n```py\nx = 1. + y\n```\nafter")
    assert _sentences(text) == [
        "What changed", "The parser reads __init__ now, see the doc.", "first", "second, done",
        "a · b", "1 · 2", "x = 1. + y", "after"]


@pytest.mark.parametrize("text, said", [
    ("Fixed. It works! Really? Yes", ["Fixed.", "It works!", "Really?", "Yes"]),
    ("改好了。测试通过！还有吗？没有了", ["改好了。", "测试通过！", "还有吗？", "没有了"]),
    ("Use v2.10.1, e.g. the one at http://a.b/c?d=e. Then go", ["Use v2.10.1, e.g. the one at http://a.b/c?d=e.", "Then go"]),
    ("他说「好。」然后走了", ["他说「好。」", "然后走了"]),
    ("the header of\nthe parser is wrong", ["the header of the parser is wrong"]),
    ("解析器的\n表头不对", ["解析器的表头不对"]),
    ("**Result**\nIt works", ["Result", "It works"]),
    ("Open Settings > Voice. From 80 ms -> 20 ms, that is > 5.", ["Open Settings > Voice.", "From 80 ms -> 20 ms, that is > 5."]),
    ("> > quoted > twice", ["quoted > twice"]),
    ("Use the `!` operator. `a. B` is one", ["Use the ! operator.", "a. B is one"]),
    ("``code ` tick`` is <b>good</b>.<br>Next", ["code ` tick is good.", "Next"]),
    ("I moved it… the tests pass. 等一下…然后好了", ["I moved it… the tests pass.", "等一下…", "然后好了"]),
    ("In the U.S. Government it is so. Yes it is", ["In the U.S. Government it is so.", "Yes it is"]),
])
def test_where_a_sentence_ends(text, said):
    assert _sentences(text) == said


@pytest.mark.parametrize("text, said", [
    ("Done. The parser is fixed.", "The parser is fixed."),
    ("## 结论\n\n**改了什么：**\n\n1. 好的\n2. 解析器修好了，测试通过。", "解析器修好了，测试通过。"),
    ("```\nmake all\n```\n| a | b |\n\n✅ 已合入主干，明天发布。", "已合入主干，明天发布。"),
    ("Result: the parser is fixed", "Result: the parser is fixed"),
    ("已合入主干", "已合入主干"),
    ("Done.", None), ("完成。", None), ("# Only a heading", None), ("-\n", None), ("```\ncode only here\n```", None), ("", None),
])
def test_the_first_sentence_that_says_something(text, said):
    assert first_statement(text) == said


TEXT = ("看一下我们的 Canvas，想整体优化。性能瓶颈在 goal-pipeline 的\n第二步，先不动。\n\n"
        "The parser reads\nthe header twice. A café opened.\n\n- 配置在前，文件在后，置文不同")


@pytest.mark.parametrize("query, said", [
    ("性能瓶颈", "性能瓶颈在 goal-pipeline 的第二步，先不动。"),
    ("PARSER header", "The parser reads the header twice."),        # over a line break
    ("的第二步", "性能瓶颈在 goal-pipeline 的第二步，先不动。"),        # a Chinese phrase over one
    ("canvas 优化", "看一下我们的 Canvas，想整体优化。"),               # mixed
    ("goal_pipeline", "性能瓶颈在 goal-pipeline 的第二步，先不动。"),   # "-" and "_" part words
    ("cafe", "A café opened."),
    ("header 瓶颈 parser", "The parser reads the header twice."),    # the one with most of the words
    ("配置文件", "配置在前，文件在后，置文不同"),                       # its pairs only: what the index matched
    ("arse", None), ("天气", None), ("***", None), ("", None),
])
def test_the_sentence_that_holds_the_words(query, said):
    assert sentence_holding(TEXT, query) == said


def test_a_very_long_message_stays_cheap():
    long = ("word. " * 60_000) + "\n" + ("a line of a log\n" * 40_000) + "# " + " " * 50_000 + "\n" + "**" * 20_000 + "[" * 20_000 \
        + "\n\n" + "." * 50_000 + "x\n\n**bold**" + " " * 30_000 + "x\n\n" + "- " * 20_000 + "x"
    t0 = time.process_time()
    assert sentence_holding(long, "needle") is None
    assert first_statement(long + "\n\nThe parser is fixed.") is not None
    assert time.process_time() - t0 < 8
