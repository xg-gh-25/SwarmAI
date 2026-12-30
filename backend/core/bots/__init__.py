"""Bots: agents that answer for one outcome (design docs/design/2026-11-27-bots.md).

A Bot is four things: a goal (the person's words, else its definition's keeps line), an
SOP, inputs and a ledger. It is a SwarmAI session that acts for the person and
follows the system's own rules, never a set of its own: what reaches outside as the person
(a send, a publication) is left for the person, except where they made the choice that lets it
go. Its knowledge comes from every Brain; it
remembers only its ledger.

- ``definition`` — ``Bots/<id>/bot.yaml`` (name, keeps, inputs, triggers, measures,
  report) and its validation;
- ``store``      — goal, accepted SOP, watch list, paused state
  and proposals, in the app data dir under the audit write gate; changed only through
  the caller-checked routes (``routers.bots``) and, for proposals, the executor;
- ``ledger``     — one JSONL per Bot, written only by the executor, and its reader;
- ``actions``    — the actions a Bot knows and ``decide``, a pure function;
- ``inputs``     — the one contract every input fulfils: connect, how much is outstanding
  past the Bot's cursor, its threads since that cursor, personal facts, a draft and a
  close, and optionally its own measures and digest;
- ``reader``     — ②: one tool-less structured call per thread, facts mostly enums;
- ``research``   — ③: the Brains a thread may use, the executor's recall, and one sealed
  read-only unattended session (``core.unattended``) that ends with an ACTIONS block;
- ``executor``   — ⑤: decides each proposed action, runs the allowed ones and writes the
  ledger;
- ``plugins``    — how a Bot of SwarmAI's own is connected (``bot_plugins/<name>``): what each brings is said in
  its ``manifest.py`` (``manifest``: data, read whatever its code does) and filled in by its ``plugin.py``
  (``contract``). Nothing else here knows one by name;
- ``runner``     — one wake: status, the deterministic pre-check, ② → ③ → ⑤;
- ``loops``      — open loops: what the person promised and what they wait for, fed by
  an input's thread activity in memory,
  reminded once a day, listed by ``loops.open_loops``;
- ``triggers``   — the one Bot runtime: every input online from the start, a wake on work
  outstanding past each Bot's cursor, the wake a restart killed resumed, each Bot's
  local-time timer; on the person's own machine only;
- ``dm``         — the Slack DM to the person: structured fields and a link only;
- ``templates``  — the Bots the product ships as a folder to copy;
- ``report``     — the weekly report on the Bot page, read from the ledger.
"""
