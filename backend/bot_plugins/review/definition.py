"""What a review Bot's ``bot.yaml`` says beside every Bot's keys, and what the person accepts of it
(``core.bots.contract.Definition``; design 2026-12-08-bots-review §3.6, §3.10).

    method: s_some-review/references/bot-mode.md   # <skill>/<file>, the review's method
    review:                   # the review bar, each key optional
      min_confidence: 7       # 7-10: a finding below it is never a comment
      severities: [blocking, non-blocking, suggestion, nitpick]  # the ones that may be comments
      when_clean: summary     # summary | silent: nothing at all is written on a clean change
      stable_after_s: 600     # 0-1800: how long after a revision was made it is reviewed
      every_change_from: [crux]   # crux, github: review every change in that queue (default: none)

``method`` names one file of a skill written for a
Bot that reviews a change: ``<skill folder>/<path in it>`` (a relative path of ``.md`` file,
no ``..``). What a wake uses is the copy of its text the person accepted (``method`` of
``accepted.json``: ``{"name", "sha", "text", "at"}``; ``bot_plugins.review.method``), never the file.

``review`` is a review Bot's bar, enforced by code
(``bot_plugins.review.review.parse_review`` and ``_one``), never by a prompt: ``min_confidence``
(7-10, default ``review.COMMENT_MIN``), ``severities`` (a non-empty subset of
``review.SEVERITIES``, default all), ``when_clean`` (``summary``, default, or ``silent``: a
review where no finding passes the bar writes nothing on the change) and
``stable_after_s`` (0-1800, default ``review.STABLE_S``: how long after a new revision
was made it is reviewed; a merged one is reviewable at once). These four only make the Bot
quieter or earlier, never looser than the product's
floor, so they are not part of what the person accepts. The fifth, ``every_change_from``
(a list of ``EVERY_CHANGE_SOURCES``, default none), widens what the Bot reviews: every change
in the person's queue of that source, whatever its packages, instead of only those touching a
package a Brain binds. It counts only from the moment the person confirmed or accepted a
definition naming the source, which the acceptance keeps (``"every_change": {source: ISO time}``,
``bot_plugins.review.method.every_change_since``): for revisions made after it, and of the older ones only
for what is still open and waits for the person.
The time stays while the definition keeps the source (a rename, a resume or a new SOP does
not move it); a source taken out and named again, or a review input added again, gets a new one.

An acceptance of a Bot with the ``code_review`` input also has ``"review_scope": [package or
repository]``: what its Brains bind now (``method.review_scope``).

Public: ``ReviewBar``, ``REVIEW_KEYS``, ``WHEN_CLEAN``, ``EVERY_CHANGE_SOURCES``, ``DEFINITION``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from bot_plugins.review import method
from bot_plugins.review.review import COMMENT_MIN, SEVERITIES, STABLE_S

INPUT = "code_review"
#: the keys of ``review`` of ``bot.yaml``
REVIEW_KEYS = ("min_confidence", "severities", "when_clean", "stable_after_s", "every_change_from")
#: the review sources ``every_change_from`` may name
EVERY_CHANGE_SOURCES = ("crux", "github")
#: what a review with no finding past the bar writes on the change
WHEN_CLEAN = ("summary", "silent")
MIN_CONFIDENCE_RANGE = (7, 10)
STABLE_AFTER_RANGE = (0, 1800)
#: ``method``: a skill folder name, then a relative path of a ``.md`` file inside it
_METHOD_RE = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]{0,80})/((?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}/){0,4}"
                        r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}\.md)")


@dataclass(frozen=True)
class ReviewBar:
    """A review Bot's bar (module docstring, ``review``); the defaults are the product's."""
    min_confidence: int = COMMENT_MIN
    severities: tuple[str, ...] = tuple(SEVERITIES)
    when_clean: str = "summary"
    stable_after_s: int = STABLE_S
    every_change_from: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"min_confidence": self.min_confidence, "severities": list(self.severities),
                "when_clean": self.when_clean, "stable_after_s": self.stable_after_s,
                "every_change_from": list(self.every_change_from)}


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _review(raw: Any, problems: list[str]) -> ReviewBar:
    """``review`` of ``bot.yaml`` (module docstring); each wrong value is a problem and
    leaves the bar at the product's default."""
    if raw is None:
        return ReviewBar()
    if not isinstance(raw, dict):
        problems.append(f"review is a mapping of {', '.join(REVIEW_KEYS)}")
        return ReviewBar()
    for key in sorted(set(map(str, raw)) - set(REVIEW_KEYS)):
        problems.append(f"unknown key review.{key}")
    confidence, severities, when_clean, stable = COMMENT_MIN, tuple(SEVERITIES), "summary", STABLE_S
    low, high = MIN_CONFIDENCE_RANGE
    value = raw.get("min_confidence", COMMENT_MIN)
    if not _whole(value) or not low <= value <= high:
        problems.append(f"review.min_confidence is a whole number from {low} to {high}")
    else:
        confidence = value
    value = raw.get("severities", list(SEVERITIES))
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value) \
            or any(v not in SEVERITIES for v in value):
        problems.append(f"review.severities is a non-empty list of {', '.join(SEVERITIES)}")
    else:
        severities = tuple(s for s in SEVERITIES if s in value)
    value = raw.get("when_clean", "summary")
    if value not in WHEN_CLEAN:
        problems.append(f"review.when_clean is one of {', '.join(WHEN_CLEAN)}")
    else:
        when_clean = value
    low, high = STABLE_AFTER_RANGE
    value = raw.get("stable_after_s", STABLE_S)
    if not _whole(value) or not low <= value <= high:
        problems.append(f"review.stable_after_s is a whole number of seconds from {low} to {high}")
    else:
        stable = value
    every: tuple[str, ...] = ()
    value = raw.get("every_change_from", [])
    if not isinstance(value, list) or any(v not in EVERY_CHANGE_SOURCES for v in value):
        problems.append(f"review.every_change_from is a list of {', '.join(EVERY_CHANGE_SOURCES)}")
    else:
        every = tuple(s for s in EVERY_CHANGE_SOURCES if s in value)
    return ReviewBar(min_confidence=confidence, severities=severities,
                     when_clean=when_clean, stable_after_s=stable, every_change_from=every)


def _method(raw: Any, problems: list[str]) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str) or not _METHOD_RE.fullmatch(raw) or any(part in ("", ".", "..") for part in raw.split("/")):
        problems.append(f"method {raw!r} is not <skill>/<file>.md (a skill folder, then a file inside it)")
        return ""
    return raw


def _every_change(defn, kinds: Any, prior: dict, now: str) -> dict:
    """``{"every_change": {source: at}}`` of an acceptance (module docstring), ``{}`` when the
    definition names no source: the time *prior* has for it, else *now*."""
    names = defn.review.every_change_from if INPUT in kinds else ()
    kept = method.every_change_since(prior, names)
    return {"every_change": {s: kept.get(s, now) for s in names}} if names else {}


def _workspace() -> Path:
    from config import get_swarmws
    return Path(get_swarmws())


def _copy(defn, accepted: dict) -> Optional[dict]:
    """``{name, text, sha, newer, upstream_sha, why}`` of the accepted method copy, None for
    a Bot without a method (``bot_plugins.review.method.drift``)."""
    if not defn.method:
        return None
    copy = accepted.get("method") if isinstance(accepted.get("method"), dict) else {}
    copy = copy if copy.get("name") == defn.method else {}
    drift = method.drift(accepted, defn.method) or {}
    return {"name": defn.method, "text": copy.get("text"), "sha": copy.get("sha"),
            "newer": drift.get("newer", False), "upstream_sha": drift.get("upstream_sha"),
            "why": drift.get("why", "")}


class _Definition:
    def read(self, doc: Mapping[str, Any], problems: list[str]) -> Mapping[str, Any]:
        return {"method": _method(doc.get("method"), problems), "review": _review(doc.get("review"), problems)}

    def unset(self, defn, accepted: dict) -> Optional[tuple[str, str, dict]]:
        """A review runs only on the copy of its method the person accepted."""
        copy = accepted.get("method") or {}
        if defn.method and (copy.get("name") != defn.method or not copy.get("text")):
            return ("no_method", "its review method is not accepted yet: accept it on this page", {"method": defn.method})
        return None

    def accept(self, workspace: Path, defn, kinds: list[str], prior: dict, shown: Mapping[str, Any],
               now: str) -> Mapping[str, Any]:
        """The method's copy is what the skill holds now when *shown* has its sha (``method_sha``; any
        other is refused). Without one it stays the copy accepted before, and with none before it is
        refused: a method is never accepted unseen."""
        out: dict = {}
        if defn.method:
            sha, copy = shown.get("method_sha"), prior.get("method")
            if sha is None:
                # an SOP proposal accepted later never takes a method they did not see
                if not (isinstance(copy, dict) and copy.get("name") == defn.method and copy.get("text")):
                    raise ValueError("the review method was not shown to you: open it and accept it")
                out["method"] = dict(copy)
            else:
                try:
                    got = method.read_method(defn.method)
                except method.MethodError as exc:
                    raise ValueError(f"the method cannot be accepted: {exc}") from None
                if got["sha"] != sha:
                    raise ValueError("the method changed after you opened it: open it again")
                out["method"] = {**got, "at": now}
        if INPUT in kinds:
            out["review_scope"] = method.review_scope(Path(workspace))
        return {**out, **_every_change(defn, kinds, prior, now)}

    def add(self, workspace: Path, defn, kind: str, record: dict, now: str) -> Mapping[str, Any]:
        """The person's click adds the reviews of what the Bot's Brains bind now; what was there before
        it stays unreviewed, also after the input was taken away."""
        if kind != INPUT:
            return {}
        return {"review_scope": method.review_scope(Path(workspace)),
                **_every_change(defn, record["inputs"], {}, now)}

    def confirm(self, defn, accepted: dict, trust: bool, now: str) -> dict:
        """The acceptance gets the times of the sources the definition names now; changed around the page,
        its own times are nobody's and all start now."""
        from core.bots.inputs import accepted_inputs
        rest = {k: v for k, v in accepted.items() if k != "every_change"}
        return {**rest, **_every_change(defn, accepted_inputs(accepted), accepted if trust else {}, now)}

    def asked_again(self, accepted: dict) -> list:
        """The moments the person confirmed that it reviews every change of a source: one left out because no
        Brain binds its packages is reviewed from then on."""
        every = accepted.get("every_change")
        return list(every.values()) if isinstance(every, dict) else []

    def draft(self, workspace: Path, defn, problems: list[str]) -> Mapping[str, Any]:
        """The method's text and sha the form shows (accepted as this copy), the packages or
        repositories it would review, and its bar, never looser than the product's, with the sources of which
        it would review every change from its enabling on."""
        text = None
        if defn.method:
            try:
                text = method.read_method(defn.method)
            except method.MethodError as exc:
                problems.append(f"method: {exc}")
        return {"method": text, "review": defn.review.to_dict(),
                "review_scope": method.review_scope(workspace) if INPUT in defn.inputs else []}

    def shown(self, defn) -> Mapping[str, Any]:
        """The method as its skill holds it now: what Accept copies (``method_sha``)."""
        if not defn.method:
            return {}
        try:
            return {"method": method.read_method(defn.method)}
        except method.MethodError as exc:
            return {"method": {"name": defn.method, "text": None, "sha": None, "why": str(exc)}}

    def view(self, defn, accepted: dict, summary: dict) -> Mapping[str, Any]:
        """``method`` (the copy that runs, and whether its skill holds a newer one), ``review_scope``, ``review``
        and ``every_change`` (``{source: since when}``) of a Bot that reviews (it names a method or reads
        ``code_review``), and for an enabled one that reads it ``publish`` (the person's choice). ``reviewed``, for
        every Bot: a wake of late reviewed a change, so what it published stays listed once the input is
        taken away."""
        from core.bots import drafts, store
        reads = INPUT in defn.inputs
        out: dict = {"reviewed": any(isinstance(a, dict) and a.get("kind") == "review"
                                     for w in summary["last_wakes"] for a in w.get("actions") or [])}
        if defn.method or reads:
            out.update(method=_copy(defn, accepted), review_scope=list(accepted.get("review_scope") or []),
                       review=defn.review.to_dict(),
                       every_change=method.every_change_since(accepted, defn.review.every_change_from))
        if reads and not drafts.is_draft(_workspace(), defn.id):
            out["publish"] = store.chosen(defn.id, "publish")
        return out


DEFINITION = _Definition()
