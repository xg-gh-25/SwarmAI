"""No function in the backend defaults an actor or a decider to the person.

Question answered: does any function or lambda parameter in backend/ (tests excluded)
default to ``"person"`` or ``"user"`` (or a ``user:``/``person:`` label)? A default like
that turns a forgotten argument into the person's decision; who decided must always be
passed (core/caller_identity.py: routes pass ``request.state.caller``, daemon-internal
paths ``system`` or their own label). The scan reads the source, so a new default
anywhere turns it red.
"""
from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
#: values a forgotten decider would be read as
PERSON_VALUES = ("person", "user")
_SKIP_PARTS = {".venv", "tests", "node_modules", "__pycache__", "upstream"}


def _person_default(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and (
        node.value in PERSON_VALUES or node.value.startswith(("user:", "person:")))


def person_defaults(root: Path) -> "list[str]":
    """``path:line function(param=value)`` for every such default under *root*."""
    hits = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if _SKIP_PARTS & set(rel.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError:
            # a file Python cannot parse defines no function the backend calls
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            args = node.args
            positional = args.posonlyargs + args.args
            pairs = list(zip(positional[len(positional) - len(args.defaults):], args.defaults))
            pairs += [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None]
            for arg, default in pairs:
                if _person_default(default):
                    name = getattr(node, "name", "<lambda>")
                    hits.append(f"{rel.as_posix()}:{default.lineno} {name}({arg.arg}={default.value!r})")
    return hits


def test_no_parameter_defaults_to_person_or_user():
    hits = person_defaults(BACKEND)
    assert hits == [], "a parameter defaults to the person:\n" + "\n".join(hits)


def test_the_scan_finds_a_planted_default(tmp_path):
    """The scan is not vacuous: each shape of a person default is found."""
    (tmp_path / "a.py").write_text(
        "def f(by='person'):\n    pass\n"
        "async def g(*, actor='user'):\n    pass\n"
        "h = lambda answered_by='person': 1\n"
        "def k(x, actor='user:staged'):\n    pass\n"
        "def ok(kind='system', role='assistant'):\n    pass\n", encoding="utf-8")
    hits = person_defaults(tmp_path)
    assert len(hits) == 4, hits
    assert all("ok(" not in h for h in hits)
