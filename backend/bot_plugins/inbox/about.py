"""What a Bot that reads the Inbox or the calendar reads and does, for whoever builds one in a chat
(``core.bots.contract.About``)."""
from __future__ import annotations

from core.bots.contract import About

ABOUT = {
    "inbox": About(
        reads="The person's work channels, Slack and mail: new messages, one thread at a time. Never GitHub or the "
              "feeds, which have Bots of their own. Beside them it gives whether the person wrote to that participant "
              "lately, and the Brains a thread names are read for it.",
        work="Messages to answer: each new thread is read, what it needs is looked up, and a reply is prepared for the "
             "person to send in the app; what they promised and what they wait for is kept as open loops. What must be "
             "done is told to the person in one message a wake.",
        measures={
            "handled_by_hand_share": "Of the threads the person answered in the last 7 days, how many had no reply prepared.",
            "misrouted": "How many messages they answered in those days that it had put among those only to know about.",
            "stored_p90_s": "How long nearly every message (9 of 10) took from its arrival until it was in the Inbox.",
            "draft_ready_p90_s": "The same, until a reply was prepared.",
            "sent_unedited_share": "Of the replies it prepared and they sent in those days, how many went out as prepared.",
        },
    ),
    "calendar": About(
        reads="The person's Outlook calendar, today and tomorrow, read through their Outlook mail source: structured "
              "facts only (times, attendees' ids, their response). No model reads an event.",
        work="No reply and no research: the meetings that need the person (an invitation not answered, one that starts "
             "within two hours with somebody in it who waits for their reply) are lines of the message the Bot sends them. "
             "By rule: its SOP changes nothing here. It suits a timer, alone or beside another input.",
        actions={"notify_self": "Sends the person the meetings that need them, in one message."},
    ),
}
