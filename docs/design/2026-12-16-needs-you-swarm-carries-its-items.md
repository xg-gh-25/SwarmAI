---
title: "Needs You: Swarm carries its own items to the end, with no Hand to Swarm click"
created: 2026-12-16
updated: 2026-12-16
status: built
related:
  - docs/design/2026-12-14-needs-you-direct-actions.md
---

# Needs You: Swarm carries its own items to the end

## Conclusion

Needs You has two columns: the person's items and Swarm's. Before this change only four kinds
of Swarm item (a failing job, a fresh digest, a stalled or repeatedly failing CDF item) ran
by themselves, unattended. Every other Swarm item, and every AUTO item whose unattended run
did not work, waited for the person to click "Hand to Swarm". A click that only says "go" is
not a decision, so it is gone:

- **Unattended first, where that can finish the item** (`AUTO_KINDS`, unchanged; the
  unattended session's permissions are not widened).
- **Otherwise the Swarm Out session.** The backend sends the item, as one system message,
  into the Swarm Out tab's session: an ordinary session with every normal gate, shown live in
  the tab, so a gate that needs the person reaches them there and nowhere else. A session
  busy with a turn queues the message; it is never written into the running turn.
- **Bounded.** Each item is sent at most 3 times (`MAX_ATTEMPTS`), counted across its states,
  30 minutes apart (`RETRY_AFTER_S`); one reported fixed but still there waits its kind's
  window first. One attempt is open at a time.
- **To the person only with a reason of theirs.** When the attempts are spent the item becomes
  the person's only when the last attempt named one of four reasons: an intent only they
  know, an irreversible or off-machine step kept for them, their data reaching others, their
  sign-in, account or money. With none it stays Swarm's, shown as not resolved. The old fifth
  reason ("Swarm's attempts are spent") is removed; SHIP's "sessions woken and moved nothing"
  case, which used it, is Swarm's now and goes the same way.
- **The Swarm column is read-only:** each item's state (queued, running, resolved, not
  resolved and why), no buttons.

## Which session

The backend names the Swarm Out session itself (`core/swarm_hub`):

1. the Swarm Out tab's session, read from `open_tabs.json` (the frontend already writes it on
   every tab change), when the session table knows it;
2. else a session the backend started while the tab had none, until a tab shows it: the
   Swarm Out tab adopts it (`GET /api/swarm-out/hub`, `POST /api/swarm-out/hub/adopt`, the
   person's only);
3. else none: the send starts one and records it in `swarm_hub.json`.

Once the tab shows a session the record follows it, so pressing New session in the tab makes
the backend start a fresh session instead of reusing the old one. A started session no tab
has adopted counts as owned (`owned_session_ids`), so the orphan reaper does not kill it.

Rejected: a separate backend hub session no tab shows (an approval there would never reach
the person); the frontend sending each item by itself (works only while the app is open, and
the backend still could not name the session); widening the unattended session.

## How an attempt ends

The session reports it with `POST /api/attention/auto/report` (attempt id, outcome
`resolved` / `not_resolved` / `needs_person`, a note, and for `needs_person` one of the four
reasons). Only the agent session the attempt was sent to may report it, on that attempt.
With no report, the attempt closes as not resolved once the session is seen not working (not
busy, no background work, no queued message) at two passes in a row. A session waiting on the
person's answer is busy, so its attempt stays open.

A record is kept until its item is gone and a read shows the cause fixed; a kind with nothing
to read must stay gone 24 hours (`GONE_FOR_S`), so a source that blinks cannot restart the
count. A digest never reaches a session: one CDF's external-content door could not take is
tried there again, 3 times in all.

## What stays

The Inbox's own "Hand to Swarm" is unchanged: the person choosing a message to hand over is
their intent. The Health tab's fix rows were not Needs You items when this was built; they are
now (docs/design/2026-10-31-cdf-health.md § 10): every failing check and every destination
below its target is a Swarm item, every CDF alarm kind an item of its own, and the tab shows
their state with no button.
