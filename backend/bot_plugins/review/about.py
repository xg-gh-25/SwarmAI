"""What a Bot that reviews code changes reads and does, for whoever builds one in a chat
(``core.bots.contract.About``; the numbers and names are the code's own)."""
from __future__ import annotations

from bot_plugins.review import definition as d
from bot_plugins.review.review import COMMENT_MIN, SEVERITIES, STABLE_S
from core.bots.contract import About

_READS = """The changes waiting for the person's review, read with their own login from each review source this \
machine has: one revision of one change at a time, only once it stopped changing, and only when at least one of its \
packages or repositories is one the Brains bind (one is enough: the change is reviewed whole), unless the Bot takes \
every change of a source (`review.every_change_from`). Any review Bot also reviews what is still open and waits for \
the person's approval, whenever it was made (moved in the last 7 days), so enabling one starts with those. The \
packages that make a change its own are the ones the Brains bind as they were when the person accepted the Bot: one \
no Brain binds any more is out at once, one bound later waits for a new acceptance. The internal review source also \
reads the person's own changes when they turn that on in the Bot's settings. A review reads the Brains, never \
personal facts."""

_WORK = f"""SwarmAI fetches the change and its files itself; the review session only reads them (no network, no writing, \
no question), and SwarmAI checks what it found before writing it as comments on that change, up to three changes at a \
time, about `stable_after_s` after a revision is made. Then it follows the change until it is merged, abandoned or \
approved: each later revision's review sees its own open comments, an author's reply under one wakes a follow-up, and \
comments that look fixed are named for the person to resolve. The SOP is read by \
every review, beside SwarmAI's own review rules and the method. The Bot's page shows per change what it does, its key \
decisions, whether it fits what the Brains decided, its state now, and an advice computed by rule (wait, don't \
approve, can approve, fix after merge). Its comments stay drafts only the person sees until they publish them, unless \
they turn on "Sends its comments to the author once a review is done" in its settings once it is enabled: then each \
review's comments are published as the person, once, only when they have no other draft on that revision, and such a \
review reads only the Brains that bind the change's packages (none for a public repository) and only the tickets the \
change's author is on. That switch is theirs, `bot.yaml` has no key for it. No Bot approves a change. It is written \
for `triggers: [{{input: {d.INPUT}}}]`."""

_low, _high = d.MIN_CONFIDENCE_RANGE
_from, _to = d.STABLE_AFTER_RANGE

ABOUT = {d.INPUT: About(
    reads=_READS,
    work=_WORK,
    keys={
        "method": "Optional: `<skill>/<file>.md`, one file of an installed skill written for a review nobody watches (its "
                  "review dimensions, its 1-10 confidence scale, the `REVIEW` block it ends with). Check that the file "
                  "exists in that skill. The person accepts a copy of it with the Bot, and the Bot runs that copy. "
                  "SwarmAI's own preamble already asks for the block's `what`, `decisions` and `direction`; a method "
                  "need not.",
        "review": "Optional, a mapping, e.g. `review: {min_confidence: 8, when_clean: silent}`, every key optional; SwarmAI enforces it, not the method, and none of the first four "
                  "is looser than the default: they only make the Bot quieter or earlier. "
                  f"`min_confidence` ({_low}-{_high}, default {COMMENT_MIN}: a finding below it is never a comment). "
                  f"`severities` (a list of {', '.join(f'`{s}`' for s in SEVERITIES)}: which may be comments, default "
                  f"all). `when_clean` ({' or '.join(f'`{w}`' for w in d.WHEN_CLEAN)}, default `summary`: a comment on "
                  "every reviewed revision; `silent`: nothing is written on a change where no finding passes the bar). "
                  f"`stable_after_s` ({_from}-{_to}, default {STABLE_S}: how long after a revision was made it is "
                  "reviewed; smaller suits packages that merge within minutes). "
                  f"`every_change_from` (a list of {', '.join(f'`{s}`' for s in d.EVERY_CHANGE_SOURCES)}, default none; "
                  "`github` is GitHub, any other the internal review source): every change the person is asked to review on that "
                  "source, whatever its packages: what is open and waits for them when they enable the Bot (or confirm the changed "
                  "definition of one that runs), and everything after. Write it only when the person said they want every change.",
    },
    actions={
        "draft_review": "Writes what a review found as comments on the change, as drafts only the person sees.",
        "publish_review": "Sends a review's comments to the change's author.",
        "resolve_review": "Marks a comment that looks fixed as resolved.",
    },
    measures={
        "reviewed_share": "Of the revisions it took up in the last 7 days, how many it reviewed to the end.",
        "review_ready_p90_s": "How long nearly every review (9 of 10) took, from when it could begin until its comments were there.",
        "fixed_share_open": "Of its comments of the last 7 days that were published, on changes still open: how many are resolved.",
        "fixed_share_merged": "The same on changes that were merged.",
    },
)}
