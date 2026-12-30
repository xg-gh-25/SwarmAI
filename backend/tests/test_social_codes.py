"""Every code the publishing Bot's backend gives has a text on the page, in both languages
(bot_plugins/publishing/codes.py, desktop/src/i18n/locales/{en,zh}/ui/Publish.json).

What is tested: no part raises a code outside the closed lists; each code, and each value a text
is chosen by (a step, a place, a cover, a rate), has its key in both languages; a text names no
parameter its code does not have.
Methodology: the codes are read out of the source by its syntax tree, the texts out of the files.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from bot_plugins.publishing import cards, codes, learning, steps

BACKEND = Path(__file__).resolve().parents[1]
TEXTS = {lang: json.loads((BACKEND.parent / f"desktop/src/i18n/locales/{lang}/ui/Publish.json").read_text("utf-8"))
         for lang in ("en", "zh")}
#: which argument of a call is its code, and the lists it may come from
RAISED = {"Refused": (0, [codes.REFUSALS]), "NotFound": (0, [codes.REFUSALS]), "Invalid": (0, [codes.REFUSALS]),
          "CardProblem": (0, [codes.PROBLEMS]), "DrawFailed": (0, [codes.REFUSALS, codes.RUN_REASONS]),
          "End": (1, [codes.RUN_REASONS]), "_Failed": (0, [codes.WINDOW_ERRORS]), "add": (0, [codes.PROBLEMS])}
#: what the page adds to the params of a code (words.ts)
ADDED = {"finding_not_enough": {"missing"}, **{f"compared_{m}": {"rate", "rest", "n", "n_rest"} for m in learning.RATES}}


def _constants(node):
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)] \
        if isinstance(node, (ast.Constant, ast.IfExp)) else []


def raised():
    for file in (BACKEND / "bot_plugins/publishing").glob("*.py"):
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
    assert len(found) > 50 and {"busy", "claim_used", "no_chrome", "score_low"} & {c for _, c, _ in found}
    assert [(f, c) for f, c, lists in found if not all(c in known for known in lists)] == []


def keys() -> "dict[str, tuple[str, ...] | None]":
    """key -> the params its text may name; None: not compared."""
    out: dict = {}
    for prefix, known in (("problem", codes.PROBLEMS), ("reason", codes.RUN_REASONS), ("window", codes.WINDOW_ERRORS)):
        out.update({f"{prefix}_{code}": params for code, params in known.items()})
    for code, params in codes.FINDINGS.items():
        if code == "next_note":         # the judgment's own words
            continue
        out[f"finds_{code}"] = (*params, "what")
        if code not in ("better", "worse"):
            out[f"finding_{code}"] = params
    # a refusal is said by its own text, or as what stops a note or a drawing
    out.update({f"refused_{c}": () for c in codes.REFUSALS if c not in (*codes.RUN_REASONS, "bad_source")})
    out["problem_card_too_long_by"] = codes.PROBLEMS["card_too_long"]
    out.update({f"metric_{m}": () for m in learning.RATES} | {f"compared_{m}": () for m in learning.RATES}
               | {f"value_{m}": ("rate",) for m in learning.RATES})
    out.update({f"run_{s}": () for s in ("material", "writing", "review", "pages")})
    out.update({f"where_{w}": ("card",) for w in ("title", "body", "tags", "card")} | {"where_post": ("post",)})
    out.update({f"cover_{c}": () for c in (*cards.SPEC, "film")} | {f"titleForm_{f}": () for f in steps.TITLE_FORMS})
    return out


@pytest.mark.parametrize("lang", TEXTS)
def test_every_code_has_a_text_that_names_only_its_params(lang):
    texts = TEXTS[lang]
    assert [k for k in keys() if not texts.get(k)] == []
    wrong = {k: sorted(set(re.findall(r"{{(\w+)}}", texts[k])) - {*params, *ADDED.get(k, ())})
             for k, params in keys().items()}
    assert {k: v for k, v in wrong.items() if v} == {}
