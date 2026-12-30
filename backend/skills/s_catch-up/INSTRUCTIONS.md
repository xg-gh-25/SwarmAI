# Catch-up

The person ran other things and came back. They remember their own last message and nothing
after it. From this one reply they must know where the work stands and be able to decide.

## 1. Which stretch

| They ask | Cover |
|---|---|
| where are we, is it done | what changed since their last message before this one, and what they asked for that is still open; when nothing changed, the state of what they asked for |
| what is left | everything they asked for in this chat that is not finished |
| what did this chat do | the whole chat |
| is all of a design, a feature or a request done | its items, one by one: open the document or the request and compare each item with what is really there |

A notice from a background task or a result from another agent is not a message of theirs. When
this chat has no earlier work, look at the work they name; when they name none, say so and ask
which work they mean.

## 2. Look first, read-only

While you look, change nothing and start nothing: no edit, build, test run, push or dispatch. A
repair you find on the way waits until the person has heard where things stand (section 4). Read
the state as it is now, only of what this chat touched:

- background tasks and runs sent elsewhere: running, ended, failed, or waiting for an answer;
- landed changes: are they in, and what did their checks say;
- what is built and what is running: does it hold the change;
- questions to the person still open, also those asked before their last message.

The chat says what was asked and what to look at, never what is true now. What you could not
see, or what would take a long run to find out, is "not checked", never "done".

## 3. The answer

1. **First sentence:** is it done, and what waits on them. When nothing does, say "nothing
   waits on you".
2. **What changed for them**, under about 100 words: one short line per thing they asked for,
   saying what came of it and whether it is done, still running, failed or not checked. Each
   line is true when read alone. A thing that waits on them is not done. For a long design, one
   line for all that is done, then one line for each item that is not.
3. **What they have to decide or do**, riskiest first, only when there is something. For each:
   the decision, your recommendation, what it rests on, what can go wrong, and what waiting
   costs when that is more than time. Write "unknown" for a fact that is missing. Only what they
   alone can do: work you can do yourself does not belong here, and never make up a decision to
   fill the section.
4. **What you go on with by yourself**, in one line, when there is something.

If they also asked something else ("why so slow?"), answer it in a line, from what you saw.

Write it the way you would say it to them:

- Call each thing by the name they used. No ids, hashes, paths, commands or test counts, unless
  they need one to act.
- Say it here in full; never send them to an earlier message.
- No table of stages. A picture only when one already exists and shows a change they can see.

The reply rules stay as they are; the closing lists of what is left and of next steps name in a few
words what the answer explained. If you ask a decision with the question tool, the question itself
carries all that point 3 asks for: they choose before they read the answer. In a channel, or where
nobody watches, do not use that tool for it: the first option would count as their choice. Write
the decision in the answer, leave it open, and do nothing that depends on it.

## 4. Then go on

Their question approves nothing new. Go on only with work they already asked for, that they did not
stop, that does not wait for their yes, and that is not already running elsewhere. Sending,
publishing, restarting and deleting keep the approval they need anyway.

**Work that takes more than a few minutes** you start where it runs by itself (a background task,
another machine) and then answer at once: the answer says it runs, and its end brings you back.
The person never waits for it to hear where things stand.

**Short work** you do in the same turn; do not stop at the answer. Before the first command that changes or runs something,
write them two sentences, as text (a thought is not seen): "Not yet: the export still drops a row,
the other two are done, and nothing waits on you. I am fixing the export now." When a decision
waits on them, name it there with your recommendation.

The answer of section 3 then ends the turn, with the state as it is by then. It says what had
failed, and it is whole: nothing in it is "as said above".
