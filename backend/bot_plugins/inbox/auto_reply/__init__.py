"""Automatic replies of the Inbox Bot: only when it is certain, and only once the person turned
it on.

Design: ``docs/design/2026-12-28-inbox-auto-reply.md``. A program decides, never the Bot's model
session: it goes through seven lines in order (``lines``), and the first that does not hold
leaves the reply a draft, with that line in the ledger (``inbox_auto_replies``). In Trial a
reply that passes is listed; On, it waits two minutes in the person's sight, is checked again
and goes out through ``core.messages.send``.

- ``settings``   what the person set, trusted only with its recorded hash
- ``directory``  the company's people directory a toolkit may bring, and who is a leader
- ``writer``     whether a colleague's assistant says who it is: its mark, or an introduction
- ``facts``      what an answer may rest on, opened again before it is used
- ``questions``  the model's four questions; every message in them is data
- ``lines``      the seven lines
- ``engine``     which messages, the wait, the send, a restart
- ``views``      what the page shows
"""
