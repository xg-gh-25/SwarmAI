---
title: The Inbox Bot answers by itself, only when it is certain
created: 2026-12-28
updated: 2026-12-29
status: active
---
# The Inbox Bot answers by itself, only when it is certain

Status: in force. Code: `backend/bot_plugins/inbox/auto_reply/` (one file per concern, listed in its
`__init__.py`), `backend/bot_plugins/inbox/routes.py`, `backend/core/messages/send.py`,
`desktop/src/botPlugins/inbox/AutoReply.tsx`, `desktop/src/botPlugins/inbox/AutoReplySettings.tsx`.

## What it is

The Inbox Bot prepares replies and the person sends them. This adds one exception, off until the
person turns it on: a Slack reply goes out by itself when a program finds that **every one of
seven lines holds**. The person's rule is "entirely certain that it can be answered, and entirely
certain of the content". No model can state such a certainty about itself, so the product turns it
into conditions that are each checked on their own; one that does not hold, or cannot be checked,
leaves the reply a draft. It is meant to answer few messages. There is no target for how many.

The Bot's own model session takes no part in it: it neither decides nor sends.

## The seven lines

In order; the first that does not hold is written down with the reason, and is what the page shows.

| | Line | Checked by |
|---|---|---|
| 1 | A 1:1 direct message in Slack, or an @mention of the person, from a colleague of the same workspace. No guest, nobody outside, no bot, and not where people outside read along. What Slack does not say is not assumed. | code, live |
| 2 | Not a leader of the person: nobody in their management chain at any height, nobody of a higher level. And nobody the person always wants to be asked about. | code, asked of the directory |
| 2a | A colleague whose assistant writes from the colleague's own account: only the assistant is answered, and by its name. | code; two judgements where the message does not begin with the assistant's name |
| 3 | The conversation read again now: the question is the newest message and unchanged, the person has not answered, reacted, or written there in the last 10 minutes. | code, live |
| 4 | One clear question of fact. Never a request, a decision, a date or promise, an opinion; never about one person (their character, performance, health, whereabouts, wishes; whether a team knows or uses something is not that), pay, hiring or performance, money, a customer or contract, security, an incident or a credential; never somebody upset; never a message that says how it wants to be answered. | code, then a model question |
| 5 | The reply is one source, whole and word for word, and the program can open it again. | code |
| 6 | Two judgements, neither knowing of the other: one asks whether the reply may be sent, the other is told to find what is wrong with it. | two model questions |
| 7 | No program talks to a program: not after a machine's message, and not a second time before a person has written. No limits on volume. | code |

**What Slack does not say.** A Slack app is told a person's team and whether they are a guest. The
Slack server for agents tells neither, and its "shared" is true for every conversation of a
company-wide Slack. So there: a sender counts as of the same workspace only when their mail address
is of the person's own company (never of a provider anyone can have an address at), in a direct
message and in a channel. A direct message then has nobody outside in it. Of a channel called shared,
one search is asked, only here and only then: a hit in that very channel says exactly whether it is
shared outside the company, or about to be (`is_ext_shared`, `is_pending_ext_shared`). It is held
when it is, and when no hit says so. The workspace or organisation id that server puts on a message
(`team`) is the conversation's, not the writer's, and is no sign of anybody being outside. That a
sender is no guest cannot be told there. Line 2 stands in for it: whoever passes is known to the
company's directory with a level, or was named by the person. Such a sender gets no answer from
public channels, which a guest could not read.

**Who is a leader** is never kept. It is asked at the decision and again right before the send, so
a change of manager counts from the next message. The page may show an answer up to a day old; a
send never uses that one. With no answer, or one that lacks the person's level or manager,
everybody is held.

**The directory** is a company's, and the product knows no company. An internal toolkit may
declare one command in its `toolkit.toml`:

```toml
[people_directory]
lookup = "bin/people-lookup"
```

It gets one or more workspace user names as arguments and answers on stdout with exit 0:

```json
{"people": {"<name>": {"found": true, "level": 7, "chain": ["<manager>", "<their manager>"]}}}
```

`level` is a whole number, higher is more senior; `chain` runs from the nearest manager up. What
the directory cannot tell is left out. Without a directory the setting cannot be turned on until
the person chooses to be asked about everybody but the people they name.

**A colleague's assistant** (2a). The person says whose assistant writes from whose account, and
what it calls itself; one account may have several names, and all count.

*A message that begins with the name* is the assistant's, for certain: `:sparkles: Nova：Kim, one
more thing`, with either colon, bold or not, with a mention before or after it. The emoji makes it a
mark. Without one, "Nova:" counts only when what follows speaks to the person, by a greeting, their
own name or a mention of them ("Kim, ...", "Hi Kim,"), and not of an "it": "Nova: our new cluster is
up", "Nova: Great, which port?" and "Nova: which region?" may be about a thing of that name. Such a message is not asked about again: who wrote it is no question for the judgements.

*From the first such message on, one without the mark is the colleague's own*, in whatever
conversation the mark was seen, and whatever was introduced before. It stays a draft and no model is
asked. This is the half that keeps the person safe: the colleague may be their manager.

*While none was seen*, a message can be the assistant's when it says so itself ("This is Nova"), or
when the assistant introduced itself in this conversation in the last 14 days; and both judgements
of line 6 must say that it wrote the message. They are asked in the first case too: words are easily
misread ("This is Nova, our new cluster"), and here they lift the rule on leaders. Otherwise it is
the colleague's, which stays a draft.

The Inbox says "Nova (Ana's assistant)" for a marked message, also while automatic replies are off,
and so are triage, drafts and the Bot told. What is stored stays as Slack gave it. The reply goes to
the name of the mark. The rule on leaders is not asked for the assistant, since it is not the person it writes
for. "This was the person" on the page corrects one, and the correction is shown to later
judgements; where the mark decided, no judgement is asked, and the page says so.

**What an answer may rest on** (5):

- the person's own earlier message in the same conversation, or in a channel that everyone in the
  workspace can read. Never one that was itself sent automatically, or one wrong answer would
  then prove itself; and no channel message for a guest;
- an entry resting on the person's own words in a Brain **they opened for answers**;
- a short text file of the workspace, or of a folder there, **they named for answers**.

**The reply is one of those sources, whole and unchanged.** The model writes nothing and copies
nothing: it names a source by its number, and the program sends that one. A source is

- a message of the person's, all of it;
- an entry of a Brain, all of it;
- a text file, all of it.

So nothing can be shortened, joined or cut out of its sentence, and what narrows a statement goes
out with it. No source is: one that quotes somebody or holds code (then it is not all the person's
own), one longer than 600 characters, one that holds a credential, a file that begins with a header
block. The settings refuse such a file with the reason; one answer to a file, in a folder, is the way
to write them. No reply is: one
that calls somebody or asks something, and one with a day that moves ("tomorrow" meant another day
then). Whether the source answers this question, and means here what it meant there, is what the two
judgements are for.

This costs answers. A question that needs one word more than the source has stays a draft, and so
does one whose answer stands in the middle of a long message, or in another language.

**A message is data.** Everything written by others is inside a nonce fence and the calls have no
tool but their answer. A message that gets past line 4 can still at most choose among what the
person already said, each whole: an approval nobody gave cannot be written, whatever the models are
talked into.

## From a message to a reply

```
off    nothing is decided
trial  held | would_send                      nothing is ever sent
on     held | waiting (2 min) -> sending -> done
              waiting -> stopped | held | again
```

- Decided are open messages that wait on a reply and arrived after the mode was turned on, at most
  24 hours ago, once each. Turning it on never answers what was already there.
- **Two minutes** in the person's sight, with Stop and Send now. Send now ends the wait, no check.
- **The last look** makes lines 1, 2, 3, 5 and 7 again on what is there now, then reads the mode,
  whether the message still waits on a reply (the person may have moved it to "just know", or muted
  the sender) and whether the channel is still on. Lines 4 and 6 are not repeated: they judged a
  text that must be unchanged.
- **The one send path.** `core.messages.send.send_item` sends, as it does for the person: recipient
  read again and compared, credentials looked for, the send reserved before it is handed over. The
  origin `auto:inbox-reply` tells it apart, and no route can set it.
- **One winner.** Leaving `waiting` is one conditional statement in the database. Of Stop, Off, a
  pause and the send, exactly one succeeds.
- **Nothing goes out late.** A reply whose time passed more than 45 seconds ago, or that a restart
  found waiting, is closed and its message decided from the beginning, with a new wait.
- **Unclear is never sent again.** When Slack does not answer in time the send stays "unknown",
  is settled by later pulls like any other, and the message is never tried again.
- **One marked wrong** while On sets the mode back to Trial and stops what waits. So does saying
  that a message answered as an assistant's was the colleague's.
- **Pause or Off** stops what waits at once.
- **Take back** is two presses. The first shows the message as Slack names it, the second deletes
  it; Slack's server for agents deletes only after such a preview was approved. It counts as
  deleted once it is no longer found there.

Every decision is a row in `inbox_auto_replies`: the line that stopped it and why, the sources,
the text, what the person said of it. It lives and goes with its source, like all Inbox data.

## Who may change it

Every write is the person's (`require_person`): the setting, Stop, Send now, a mark, a correction,
taking back. The setting is a file in the Bots' protected store with its hash in the database. A
file whose hash does not match is set aside whole: everything reads as new, off and empty, and the
page says why. Were only the mode turned off, the person's next press would make somebody else's
list of files or assistants theirs. It is not one of the records whose change makes the
Bot wait to be accepted again: a broken setting turns off this one thing, not the whole Bot.

## What the person sees

- In the Inbox, above everything: what is about to go out, with its text, its sources and the time
  left. Below: what was answered (in Trial: what would have been), each with its question, sources,
  a link, Right / Wrong and Take back.
- On each message that waits: why it was not answered by itself.
- In the settings: Off, Trial, On; whom to ask about; assistants; what answers may rest on; the
  sign under a reply (on unless turned off).
- Once a day, in the Bot's own message to the person, one line with the number that went out.

## Rejected

- **The Bot's session sends.** The writer would decide about its own text, and a session that reads
  other people's messages would hold a send. The old permission ladder did this and is gone.
- **Asking the model how certain it is**, with a threshold: a number about itself, from the same
  judgement that made the answer.
- **Slack's scheduled messages for the wait.** They go out without a last look, also while the
  machine is off, and are a second send path.
- **A stored list of leaders**, or one the person keeps: it is wrong from the day somebody changes
  teams, and nobody notices.
- **A daily limit, or one for each thread.** It stops right answers and lets wrong ones through
  until it is reached. Line 7 stops the case that can run away.
- **Brains and files open by default.** A Brain is private to its keeper; what a colleague may be
  told from it is the person's to say. The General Brain is not offered: it mixes what was learned
  anywhere.
- **Web and wiki pages as sources.** The product cannot open them again as the person in general,
  nor tell who may read them.
- **A reply the model writes, compared with its sources word by word.** It was built first. Every
  comparison left a way round: words of two sentences put together ("The release is planned. Kim
  approved the budget." gives "The release is approved."), the sides of a "not" swapped, a number
  cut out of a longer one.
- **Single sentences the model points at.** Built second. A sentence cut from its message loses what
  stood beside it ("Not true. The release is approved."), two of them joined say a third thing, and
  where a sentence ends is a guess ("Nobody but Prof. Kim does").
- **A paragraph or list entry of a longer file.** Built third. What turns a statement may stand in a
  heading, in the line before the list, in the entry before, across empty lines, or the statement
  may be code or commented out. Each rule for one of these left the next shape open.
- **Free text beside the source** ("Hi, sure!"): it could carry something nobody checked.
- **Taking an unmarked message for the assistant's when the style fits**, without an introduction:
  the case where it is really the colleague, who may be a leader, is the one that matters.
- **Holding everybody whom Slack does not declare to be no guest.** Over the server for agents that
  is everybody. The directory, or the person's own list, says more than that flag.
- **Mail and GitHub.** A mail's sender is not proven the way a workspace account is, and a comment
  on GitHub is public.

## Limits

- A colleague's reply in a thread of a direct message is found since 2026-12-29, by one search a
  pull. Those from before the first pull after that update are not fetched later.
- That somebody is writing in another thread of the same direct message is seen when that thread
  began in the last 30 days.
- That a mark was seen is known from the messages the Inbox holds. Removing the Slack channel and
  connecting it again forgets it, until the next marked message.
- A colleague who writes the assistant's mark by hand is taken for the assistant. So is one who
  puts an emoji before the same name to name a thing (":rocket: Nova: which region?"): the emoji
  decides, and all else that is checked still is.
- An automatic reply is known by the ledger's record of it, and by its sign. Removing the Slack
  channel removes the record; a reply sent before that without the sign then reads as the person's
  own words.
- A colleague's own automatic replies are known by the sign only. Without it one reads as the
  colleague's words. It goes no further: an automatic reply asks nothing, so line 4 stops it.
