"""What was looked at, and what came of it: the one record the delivery's line is made from.

A page is looked at from three places: the end of a chat turn (``core.turn_look``), a replay of
the feature walks (``core.feature_map.look``, in the CLI's own process) and a pipeline run's
TEST, which reads what that replay wrote. Each writes a row per page here, looked at or not;
the reply, the run's report and a Hive's result show ``merged`` rows and nothing else.

**Store**: ``<app data>/first_looks/facts/<owner>.json``, ``{"meta": {...}, "rows": [...]}``,
an owner being a session (``session_owner``: by the 12-hex key a child process knows it by) or
a pipeline run. ``meta`` is what a look in another process needs of the session: the person's
``request``, whether the work was ``dispatched``, and its ``page_for``. At most ``MAX_ROWS``
rows; a file nobody wrote for ``MAX_AGE_DAYS`` is removed, a session's with the session
(``forget``).

**A row** is ``first_look.look``'s result with ``at`` (epoch), ``id`` (which page: a file, or a
feature's page), ``page`` (its name) and, where known, ``path``, ``root`` and ``tree`` (the code
tree a replay ran on).

**Fixed** is a fact of the looks, not a claim: a serious finding of an earlier look whose check
the page's latest look no longer fails.

Public: ``session_owner``, ``note``, ``read``, ``meta``, ``set_meta``, ``forget``, ``merged``, ``line``,
``report_lines``, ``MAX_PAGES``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

MAX_ROWS = 200
MAX_PAGES = 30
MAX_AGE_DAYS = 30
_OWNER = re.compile(r"[A-Za-z0-9_-]{1,80}")


def session_owner(session_id: str) -> str:
    from core.app_session_id import session_key
    return f"s-{session_key(session_id)}"


def _dir() -> Path:
    from core.first_look import store_dir
    return store_dir() / "facts"


def _load(owner: str) -> dict[str, Any]:
    if not _OWNER.fullmatch(owner):
        raise ValueError(f"not an owner: {owner!r}")
    try:
        data = json.loads((_dir() / f"{owner}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = None
    except (OSError, ValueError) as exc:
        logger.warning("look facts of %s unreadable: %s", owner, exc)
        data = None
    if not isinstance(data, dict):
        data = {}
    rows, about = data.get("rows"), data.get("meta")
    return {"meta": about if isinstance(about, dict) else {},
            "rows": [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []}


def _change(owner: str, change) -> None:
    """Rewrite *owner*'s file under the store's lock: the backend and a replay both write."""
    from core.run_lock import atomic_write_json
    from core.saved_copies import locked
    _dir().mkdir(parents=True, exist_ok=True)
    with locked(_dir() / ".lock"):
        data = _load(owner)
        change(data)
        atomic_write_json(_dir() / f"{owner}.json", data)
        for e in os.scandir(_dir()):
            if e.name.endswith(".json") and time.time() - e.stat().st_mtime > MAX_AGE_DAYS * 86400:
                Path(e.path).unlink(missing_ok=True)


def note(owner: str, rows: Iterable[Mapping[str, Any]]) -> None:
    now = time.time()
    new = [{**r, "at": now} for r in rows]

    def add(data: dict[str, Any]) -> None:
        data["rows"] = [*data["rows"], *new][-MAX_ROWS:]
    if new:
        _change(owner, add)


def read(owner: str, since: float = 0.0) -> list[dict[str, Any]]:
    return [r for r in _load(owner)["rows"] if isinstance(r.get("at"), (int, float)) and r["at"] >= since]


def meta(owner: str) -> dict[str, Any]:
    return _load(owner)["meta"]


def set_meta(owner: str, **values: Any) -> None:
    if any(_load(owner)["meta"].get(k) != v for k, v in values.items()):
        _change(owner, lambda data: data["meta"].update(values))


def forget(session_id: str) -> None:
    """Remove what is kept for a session that is deleted: the person's words, its rows, and the
    looks (with their pictures) that no other record names."""
    import shutil
    from core.first_look import store_dir
    from core.saved_copies import locked
    owner = session_owner(session_id)
    if not (_dir() / f"{owner}.json").exists():
        return
    with locked(_dir() / ".lock"):
        keys = {str(r.get("key")) for r in _load(owner)["rows"] if r.get("key")}
        (_dir() / f"{owner}.json").unlink(missing_ok=True)
        for e in _dir().glob("*.json"):
            keys -= {str(r.get("key")) for r in _load(e.stem)["rows"]}
        for key in keys:
            if re.fullmatch(r"[0-9a-f]{40}", key):
                shutil.rmtree(store_dir() / key, ignore_errors=True)


# ── what is shown ────────────────────────────────────────────────────────────

def _serious(mine: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(open, fixed): the serious findings of one page's rows, in their order. A later look that
    does not have a finding closes it, and so does ``same_picture`` (the page is as it was before
    the work), when it saw all that the look with the finding saw. ``saw`` on a row: the walks
    and windows its pictures are of (core/feature_map/look); a row without it saw the whole page."""
    still: dict[str, tuple[dict[str, Any], set[str]]] = {}
    fixed: dict[str, dict[str, Any]] = {}
    for r in mine:
        if r.get("looked") is not True and r.get("reason") != "same_picture":
            continue
        found = {str(f.get("check")): dict(f) for f in r.get("findings") or [] if f.get("severity") == "HIGH"}
        saw = set(r.get("saw") or ())
        for check, (f, needs) in list(still.items()):
            if check not in found and (not saw or needs <= saw):
                fixed[check] = f
                del still[check]
        for check, f in found.items():
            fixed.pop(check, None)
            still[check] = (f, saw | (still[check][1] if check in still else set()))
    return [f for f, _saw in still.values()], [dict(f, fixed=True) for f in fixed.values()]


def merged(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One entry per page, in the order they were first looked at: its latest look, with the
    serious findings of the earlier ones that were closed since as ``fixed`` (``_serious``). What
    was found in a window that was not run again may still be there: it stays open.
    ``changed_since``: it could not be looked at again after that look."""
    by_id: dict[str, list[Mapping[str, Any]]] = {}
    for r in rows:
        by_id.setdefault(str(r.get("id") or r.get("page")), []).append(r)
    out = []
    for mine in by_id.values():
        last = mine[-1]
        undone = last.get("reason") == "same_picture"       # the page is as it was before the work
        looks = [r for r in mine if r.get("looked") is True]
        shown = looks[-1] if looks else last
        page: dict[str, Any] = {"page": str(last.get("page") or ""), "looked": bool(looks),
                                **{k: last[k] for k in ("path", "more") if last.get(k)}}
        if not looks:
            page.update(reason=last.get("reason") or "error", detail=last.get("detail") or "")
        else:
            now = [] if undone else [dict(f) for f in shown.get("findings") or []]
            still, gone = _serious(mine)
            now += [f for f in still if f.get("check") not in {n.get("check") for n in now}]
            page.update(findings=[*now, *gone], key=shown.get("key"),
                        pictures=list(shown.get("pictures") or []), fixed=len(gone),
                        serious=len(gone) + sum(1 for f in now if f.get("severity") == "HIGH"))
            if shown is not last and not undone:
                page.update(changed_since=True, reason=last.get("reason") or "error")
        out.append(page)
    return out[:MAX_PAGES]


_WHY = {
    "no_picture": "no picture of it could be made", "no_browser": "no browser to draw it on this machine",
    "browser_installing": "the browser that draws it is being installed", "unfinished": "it did not finish loading",
    "network": "it loads scripts, styles or data from the network", "too_big": "the file is too large",
    "no_model": "the model could not be reached", "no_answer": "the model gave no usable answer",
    "timeout": "it took too long", "error": "the look failed", "no_walk": "no walk shows this page",
    "not_replayed": "its walks were not replayed after the change", "not_run": "its walk did not run to its end",
    "cannot_replay": "its walks cannot run on this machine",
    "same_picture": "the change does not show in its walks' pictures",
    "ended": "the turn ended before it",
}


def line(pages: Sequence[Mapping[str, Any]], page_for: Optional[bool] = None) -> str:
    """The one line in English (a report, a command's output; the app words its own). "" for
    no page. *page_for* False: a dispatched task that did not say who its page is for."""
    if not pages:
        return ""
    looked = [p for p in pages if p.get("looked")]
    parts = []
    if looked:
        serious, fixed = (sum(int(p.get(k) or 0) for p in looked) for k in ("serious", "fixed"))
        said = f"{serious} serious" + ("" if not serious else ", none fixed" if not fixed else
                                       (", both fixed" if serious == 2 else ", all fixed" if serious > 1 else
                                        ", fixed") if fixed == serious else f", {fixed} fixed")
        parts.append(f"looked at {len(looked)} page{'' if len(looked) == 1 else 's'}, {said}")
        again = sum(1 for p in looked if p.get("changed_since"))
        if again:
            parts.append(f"{again} changed after the look")
    missed: dict[str, int] = {}
    for p in pages:
        if not p.get("looked"):
            missed[str(p.get("reason"))] = missed.get(str(p.get("reason")), 0) + 1 + int(p.get("more") or 0)
    for reason, n in missed.items():
        parts.append(f"{f'{n} ' if looked or len(missed) > 1 else ''}not looked at: {_WHY.get(reason, _WHY['error'])}")
    if page_for is False:
        parts.append("the task did not say who the page is for")
    return "Interface review: " + "; ".join(parts)


def report_lines(pages: Sequence[Mapping[str, Any]], page_for: Optional[bool], text) -> list[str]:
    """The line and each finding for a run's REPORT; *text*: the report's own escaper
    (``audit._text``), since a finding can carry a page's words."""
    said = line(pages, page_for)
    if not said:
        return []
    out = [f"- {said}"]
    for p in pages:
        for f in p.get("findings") or []:
            state = " (fixed)" if f.get("fixed") else ""
            out.append(f"  - {text(p.get('page'), 160)} · {text(f.get('check'), 8)} "
                       f"{text(f.get('severity'), 10)}{state} · {text(f.get('place'), 200)}: "
                       f"{text(f.get('what'), 600)}")
        if not p.get("looked") and p.get("page"):
            out.append(f"  - {text(p.get('page'), 200)}: "
                       f"{_WHY.get(str(p.get('reason')), _WHY['error'])}")
    return out
