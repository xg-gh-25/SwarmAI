"""Every code the Social Bot's backend gives has a text on the page, in both languages
(bot_plugins/social/codes.py, desktop/src/i18n/locales/{en,zh}/ui/Social.json).

What is tested: no part raises a code outside the closed lists; each code, and each value a text
is chosen by (a step, a place), has its key in both languages; a text names no
parameter its code does not have.
Methodology: the codes are read out of the source by its syntax tree, the texts out of the files.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from bot_plugins.social import codes

BACKEND = Path(__file__).resolve().parents[1]
TEXTS = {lang: json.loads((BACKEND.parent / f"desktop/src/i18n/locales/{lang}/ui/Social.json").read_text("utf-8"))
         for lang in ("en", "zh")}
#: which argument of a call is its code, and the lists it may come from
RAISED = {"Refused": (0, [codes.REFUSALS]), "NotFound": (0, [codes.REFUSALS]), "Invalid": (0, [(*codes.REFUSALS, *codes.PROBLEMS)]),
          "CardProblem": (0, [codes.PROBLEMS]), "DrawFailed": (0, [codes.REFUSALS, codes.RUN_REASONS]),
          "End": (1, [codes.RUN_REASONS]), "_Failed": (0, [codes.WINDOW_ERRORS]), "add": (0, [codes.PROBLEMS])}
def _constants(node):
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)] \
        if isinstance(node, (ast.Constant, ast.IfExp)) else []


def raised():
    for file in (BACKEND / "bot_plugins/social").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            name = getattr(getattr(node, "func", None), "id", None) if isinstance(node, ast.Call) else None
            if name not in RAISED or (name == "add" and file.name != "checks.py"):
                continue
            at, lists = RAISED[name]
            values = [node.args[at]] if len(node.args) > at else []
            if values and isinstance(values[0], ast.IfExp):     # its two outcomes, not what is compared
                values = [values[0].body, values[0].orelse]
            for value in values:
                for code in _constants(value):
                    yield file.name, code, lists


def test_no_part_gives_a_code_outside_the_lists():
    found = list(raised())
    assert len(found) > 50 and {"busy", "claim_used", "no_chrome", "score_low", "window_off", "not_moved", "published", "cannot_open", "edited"} & {c for _, c, _ in found}
    assert [(f, c) for f, c, lists in found if not all(c in known for known in lists)] == []


def test_every_reason_a_run_gives_is_in_the_list():
    given = set()
    for file in (BACKEND / "bot_plugins/social").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, ast.Dict) and [getattr(k, "value", "") for k in node.keys] == ["code", "params"] and isinstance(node.values[0], ast.Constant):
                given.add(node.values[0].value)
    assert len(given) > 5 and given <= {*codes.RUN_REASONS, *codes.PROBLEMS}


def keys() -> "dict[str, tuple[str, ...] | None]":
    """key -> the params its text may name; None: not compared."""
    out: dict = {}
    for prefix, known in (("problem", codes.PROBLEMS), ("reason", codes.RUN_REASONS), ("window", codes.WINDOW_ERRORS)):
        out.update({f"{prefix}_{code}": params for code, params in known.items()})
    # what readers asked; the other finding is the judgment's own words
    out["finding_asked"], out["finds_asked"] = codes.FINDINGS["asked"], codes.FINDINGS["asked"]
    # a refusal is said by its own text, or as what stops a note or a drawing
    out.update({f"refused_{c}": () for c in codes.REFUSALS if c not in (*codes.RUN_REASONS, "bad_source")})
    out["refused_cannot_open"] = ("path",)          # where the files are, to be opened by hand
    out["problem_card_too_long_by"] = codes.PROBLEMS["card_too_long"]
    out.update({f"step_{s}": () for s in ("material", "core", "plan", "channels", "writing", "review", "pages")})
    out.update({f"where_{w}": ("card",) for w in ("title", "body", "tags", "card")} | {"where_post": ("post",)})
    return out


@pytest.mark.parametrize("lang", TEXTS)
def test_every_code_has_a_text_that_names_only_its_params(lang):
    texts = TEXTS[lang]
    assert [k for k in keys() if not texts.get(k)] == []
    wrong = {k: sorted(set(re.findall(r"{{(\w+)}}", texts[k])) - {*params})
             for k, params in keys().items()}
    assert {k: v for k, v in wrong.items() if v} == {}
