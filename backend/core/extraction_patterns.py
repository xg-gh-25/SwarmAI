"""Shared extraction patterns for the memory pipeline.

Regex patterns the summarization pipeline (conversation → DailyActivity) uses. The
distillation stage that once shared them is gone, and with it the stricter decision and
lesson detectors it alone used.

Key public symbols:

- ``DECISION_PATTERNS_BROAD`` — Matches decision-indicator phrases.
- ``AGENT_MONOLOGUE``      — Matches agent internal monologue (filter).
- ``NOISE_PATTERNS``       — Matches filler/noise in user messages.
- ``is_noise_entry``       — Detect noise leaked from agent monologue or tables.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Decision patterns — detect lines recording a decision
# ---------------------------------------------------------------------------
# DECISION_PATTERNS_BROAD allows loose matching including "confirmed that" (it runs on
# raw conversation).

DECISION_PATTERNS_BROAD = re.compile(
    r"\b(?:decided to|chose (?:to|a|the)|will use|going with|recommend|"
    r"the approach is|selected (?:a|the|for)|switched to|adopted|"
    r"confirmed (?:that|working|live|the|this|we|our|it)|"
    r"approved|rejected|using .+ instead of|opted for)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Agent monologue — filter, not extract
# ---------------------------------------------------------------------------
# Covers both planning ("Let me") and status reporting ("Confirmed —",
# "Found 3 files") patterns that leak through LLM enrichment into
# Decisions sections.

AGENT_MONOLOGUE = re.compile(
    r"^(?:Let me|I'll |I need to |I should |I can |I will |"
    r"Checking |Looking at |Reading |Now |OK |Alright |"
    r"Let me also |This is |"
    r"Confirmed —|Verified —|"
    r"Item \d|Found |Good —|Wait —|Hmm)",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Noise patterns — filler in user messages
# ---------------------------------------------------------------------------

NOISE_PATTERNS = re.compile(
    r"^(?:ok|yes|no|sure|thanks|thank you|got it|right|"
    r"hmm|ah|oh|please|hi|hello|hey)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Composite noise detector for distilled entries
# ---------------------------------------------------------------------------

# Compiled once — used by is_noise_entry()
_EMOJI_PREFIX = re.compile(r"^(?:\u2705|\u274c|\u26a0\ufe0f|\U0001f534|\U0001f7e1|\U0001f535) ")

# Source-type noise (2026-08-10 ROOT-FIX): syntactically well-formed fragments that
# are NOT knowledge because of WHERE they came from \u2014 an injected UI-State snapshot,
# a build/gradle/brazil log line, or raw conversation carrying an attachment marker.
# These slipped past is_noise_entry (no table/emoji/monologue shape) and got
# mis-classified as [correction]/[pitfall]. Signatures are deterministic + anchored so
# a real lesson merely MENTIONING these words is not caught (see the precision test).
_SOURCE_NOISE_PATTERNS = re.compile(
    r"(?:"
    r"^#*\s*Current UI State\b"                                  # injected UI-State block
    r"|^#*\s*Your dispatched runs \(changed since your last turn\)"  # dispatch digest
    r"|^(?:Hives with|No Hive has) room (?:now )?\(as of "         # which Hives have room
    r"|what you are currently showing the user in the app"
    r"|request-time snapshot"
    r"|^\s*>\s*(?:Configure project|Task\s*:)"                    # gradle/brazil build log
    r"|\[Attached file:\s*[^\]]+\]"                              # raw chat turn w/ attachment
    r")",
    re.IGNORECASE,
)


def is_noise_entry(entry: str) -> bool:
    """Detect noise entries leaked from agent monologue or table fragments.

    Used by the distillation hook to filter entries before writing to
    MEMORY.md. Must be kept in sync with ``AGENT_MONOLOGUE`` above.
    """
    # Table fragments: starts with |
    if entry.startswith("|") or re.match(r"^\|.*\|.*\|", entry):
        return True
    # Source-type noise: injected UI-State, build logs, attachment-carrying chat turns
    # (well-formed text that is not knowledge because of its SOURCE — 2026-08-10 root-fix).
    if _SOURCE_NOISE_PATTERNS.search(entry):
        return True
    # Agent internal monologue
    if AGENT_MONOLOGUE.match(entry):
        return True
    # Emoji-prefix status markers. A BARE marker ("✅ done", "🟡 wip") is noise — but a
    # CURATED entry that merely OPENS with an emoji yet carries a **bold title** or
    # substantial content ("🟡 **Frontend reconcile race** — GUARDED …") is real knowledge,
    # NOT noise (run_85beeb04: the old blanket rule wrongly flagged 8 real MEMORY
    # Open-Thread/COE entries). Discriminate: emoji-prefixed IS noise only when it lacks a
    # bold title AND is short (a bare status word, not a titled/described entry).
    if _EMOJI_PREFIX.match(entry):
        rest = _EMOJI_PREFIX.sub("", entry, count=1).strip()
        # Gate-2 (run_85beeb04): AGENT_MONOLOGUE at line 163 is anchored at ^, so the emoji
        # prefix HIDES a monologue from it ("✅ I'll diagnose…" doesn't match there). Re-check
        # the STRIPPED rest — else emoji-prefixed monologue escapes as non-noise into MEMORY.
        if AGENT_MONOLOGUE.match(rest):
            return True
        # A real **bold span** (balanced, non-empty) marks a curated titled entry — a stray
        # "**" must NOT whitelist junk (Gate-2), so require a full span, not a substring.
        has_bold_title = bool(re.search(r"\*\*[^*]+\*\*", rest))
        is_substantial = len(rest) >= 30
        if not has_bold_title and not is_substantial:
            return True
    return False


def structural_noise(text: str) -> bool:
    """True if `text` is STRUCTURAL noise (all-store tier, NO length floor).

    == the semantics of ``is_noise_entry``: table fragments, agent monologue,
    emoji-prefix status markers, plus empty/whitespace-only text. NO ≥5-word
    floor, NO machine-broadcast check. Returns True == reject.
    """
    if not text or not text.strip():
        return True
    return is_noise_entry(text)
