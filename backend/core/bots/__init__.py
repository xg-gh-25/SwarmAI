"""Bots: agents that answer for one outcome (design docs/design/2026-11-27-bots.md).

A Bot is six things: a goal (the person's words), an SOP, a policy, inputs, a runtime
and a ledger. Its knowledge comes from every Brain; it remembers only its ledger.

- ``definition`` — ``Bots/<id>/bot.yaml`` (name, keeps, inputs, triggers, runtime.home,
  measures, report) and its validation;
- ``store``      — policy, goal, Brain visibility, accepted SOP and scripts, paused state
  and proposals, in the app data dir under the audit write gate; changed only through
  the caller-checked routes (``routers.bots``) and, for proposals, the executor;
- ``ledger``     — one JSONL per Bot, written only by the executor, and its reader;
- ``policy``     — the policy's shape and ``decide``, a pure function;
- ``inputs``     — what an input gives a Bot: threads since a cursor, personal facts, a
  draft and a close, and optionally its own measures and digest (the Inbox's:
  ``core.inbox.bot_input``);
- ``reader``     — ②: one tool-less structured call per thread, facts mostly enums;
- ``research``   — ③: the Brains a thread may use, the executor's recall, and one sealed
  read-only unattended session (``core.unattended``) that ends with an ACTIONS block;
- ``executor``   — ⑤: decides each proposed action, runs the allowed ones, writes the
  ledger and runs the accepted measures;
- ``runner``     — one wake: status, the deterministic pre-check, ② → ③ → ⑤;
- ``loops``      — open loops: what the person promised and what they wait for, fed by
  an input's thread activity in memory (the Inbox: ``core.inbox.open_loops``),
  reminded once a day, listed by ``loops.open_loops``;
- ``triggers``   — an input's own events and each Bot's local-time timer;
- ``dm``         — the Slack DM to the person: structured fields and a link only;
- ``templates``  — the Bots the product ships (the Inbox Bot, made when an Inbox
  conversation source is connected);
- ``report``     — the weekly report on the Bot page, read from the ledger.
"""
