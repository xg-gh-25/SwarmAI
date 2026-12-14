"""Bots: agents that answer for one outcome (design docs/design/2026-11-27-bots.md).

A Bot is six things: a goal (the person's words, else its definition's keeps line), an
SOP, a policy, inputs, a runtime and a ledger. Its knowledge comes from every Brain; it remembers only its ledger.

- ``definition`` — ``Bots/<id>/bot.yaml`` (name, keeps, inputs, triggers, runtime: home,
  always_on, needs_private, delegate; measures, report) and its validation;
- ``runtime``    — where a Bot runs: its needs (from its definition and policy), what each
  place offers, and the check of its home (every unmet need in words);
- ``store``      — policy, goal, Brain visibility, accepted SOP and scripts, paused state
  and proposals, in the app data dir under the audit write gate; changed only through
  the caller-checked routes (``routers.bots``) and, for proposals, the executor;
- ``ledger``     — one JSONL per Bot, written only by the executor, and its reader;
- ``policy``     — the policy's shape and ``decide``, a pure function;
- ``inputs``     — the one contract every input fulfils: connect, how much is outstanding
  past the Bot's cursor, its threads since that cursor, personal facts, a draft and a
  close, and optionally its own measures and digest (the Inbox's:
  ``core.inbox.bot_input``);
- ``reader``     — ②: one tool-less structured call per thread, facts mostly enums;
- ``research``   — ③: the Brains a thread may use, the executor's recall, and one sealed
  read-only unattended session (``core.unattended``) that ends with an ACTIONS block;
- ``executor``   — ⑤: decides each proposed action, runs the allowed ones, writes the
  ledger and runs the accepted measures;
- ``review``     — the second kind of work (an input whose work is ``review``): one revision
  of a change fetched, one sealed read-only review session, its REVIEW block checked and
  its comments drafted (published only when the policy says so), one record per change;
- ``method``     — a review Bot's method (a skill file, accepted as a copy) and the review
  scope its Brains bind;
- ``delegate``   — ③ sent to another place through Swarm Out: only the facts and the
  internal-ok Brains travel; a delegation no place takes runs at home;
- ``hosting``    — the Host side of a Bot whose home is another machine: its package out,
  that machine's records into this ledger (the only writer);
- ``hosted``     — that machine's side: the package, the outbox, the hosted wake;
- ``runner``     — one wake: status, the deterministic pre-check, ② → ③ → ⑤;
- ``loops``      — open loops: what the person promised and what they wait for, fed by
  an input's thread activity in memory (the Inbox: ``core.inbox.open_loops``),
  reminded once a day, listed by ``loops.open_loops``;
- ``triggers``   — the one Bot runtime: every input online from the start, a wake on work
  outstanding past each Bot's cursor, the wake a restart killed resumed, each Bot's
  local-time timer (and the hosting sync on the person's machine);
- ``dm``         — the Slack DM to the person: structured fields and a link only;
- ``templates``  — the Bots the product ships (the Inbox Bot, made when an Inbox
  conversation source is connected);
- ``report``     — the weekly report on the Bot page, read from the ledger.
"""
