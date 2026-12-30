"""The Inbox Bot over HTTP (``routes``). Its automatic replies (``/api/inbox/auto``;
design ``docs/design/2026-12-28-inbox-auto-reply.md``). The desktop mirror is
``desktop/src/botPlugins/inbox/auto.ts``.

- ``GET  /api/inbox/auto``                      -> ``AutoOut``: the setting, what waits, what the
  trial would have sent, what was answered in the last 30 days
- ``PUT  /api/inbox/auto/settings``   ``AutoSettingsIn``  -> ``AutoOut`` (409 ``{code, value}``)
- ``GET  /api/inbox/auto/held-back?again=``     -> ``HeldBackOut``: who the leader rule holds now
- ``POST /api/inbox/auto/{id}/stop`` | ``/now`` -> ``AutoOut``
- ``POST /api/inbox/auto/{id}/mark``  ``AutoMarkIn``      -> ``AutoOut``
- ``POST /api/inbox/auto/{id}/writer`` ``AutoWriterIn``   -> ``AutoOut``
- ``POST /api/inbox/auto/{id}/take-back`` ``AutoTakeBackIn`` -> ``TakeBackOut``: without
  ``confirm`` what will be deleted; with it, it is

Every one of these but the first is the person's (403 for any other caller).

- ``GET  /api/inbox/groups``                    -> ``list[GroupOut]`` (what groups said lately without naming
  the person, one entry a group, newest first; in no lane and no count)
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class AssistantIO(BaseModel):
    account: str = Field(max_length=200)
    name: str = Field(max_length=40)


class AutoSettingsOut(BaseModel):
    mode: Literal["off", "trial", "on"] = "off"
    since: str = ""
    ask_for: list[str] = Field(default_factory=list)
    only_some: bool = False
    only_for: list[str] = Field(default_factory=list)
    assistants: list[AssistantIO] = Field(default_factory=list)
    brains: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    sign: bool = True


class AutoSettingsIn(BaseModel):
    """Only the fields given are changed."""
    model_config = {"extra": "forbid"}
    mode: Optional[Literal["off", "trial", "on"]] = None
    ask_for: Optional[list[str]] = Field(default=None, max_length=200)
    only_some: Optional[bool] = None
    only_for: Optional[list[str]] = Field(default=None, max_length=200)
    assistants: Optional[list[AssistantIO]] = Field(default=None, max_length=50)
    brains: Optional[list[str]] = Field(default=None, max_length=50)
    files: Optional[list[str]] = Field(default=None, max_length=50)
    sign: Optional[bool] = None


class AutoSourceOut(BaseModel):
    kind: Literal["said", "brain", "file"]
    label: str = ""
    url: str = ""
    text: str


class AutoWriterOut(BaseModel):
    who: Literal["assistant", "colleague"]
    name: str
    why: str                     # says_so | judged | no_introduction | not_sure
    corrected: Optional[Literal["assistant", "colleague"]] = None


class AutoReplyOut(BaseModel):
    id: str
    item_id: str
    #: waiting | sending | would_send | sent | unknown | failed | taken_back | held | stopped
    state: str
    line: str = ""
    reason: str = ""
    params: dict[str, str | int] = Field(default_factory=dict)
    author: str = ""
    account_name: str = ""       # the colleague whose account an assistant wrote it from (ItemOut)
    where: str = ""
    message: str = ""
    message_url: str = ""
    text: str = ""
    why: str = ""                # why it could be answered
    sources: list[AutoSourceOut] = Field(default_factory=list)
    writer: Optional[AutoWriterOut] = None
    mark: Optional[Literal["right", "wrong"]] = None
    due_at: Optional[str] = None
    at: str
    url: str = ""                # the reply in Slack
    can_take_back: bool = False


class AutoOut(BaseModel):
    settings: AutoSettingsOut
    outside: Literal["", "changed", "unchecked"] = ""   # changed outside the page, so set aside
    mode_now: Literal["off", "trial", "on"]   # off while the Bot is paused or its records wait
    has_directory: bool
    marks: dict[str, int]
    waiting: list[AutoReplyOut]
    trial: list[AutoReplyOut]
    answered: list[AutoReplyOut]


class HeldPersonOut(BaseModel):
    name: str
    rule: Literal["chain", "level", "directory_sender"]
    height: int = 0              # chain: 1 is the person's manager


class HeldBackOut(BaseModel):
    at: Optional[str] = None
    people: list[HeldPersonOut] = Field(default_factory=list)
    problem: str = ""            # no_directory | no_slack | directory_you | directory_silent | slack_silent


class AutoMarkIn(BaseModel):
    mark: Optional[Literal["right", "wrong"]] = None


class AutoWriterIn(BaseModel):
    who: Literal["assistant", "colleague"]


class AutoTakeBackIn(BaseModel):
    confirm: bool = False


class TakeBackOut(BaseModel):
    done: bool
    text: str = ""
    to: str = ""
    preview: str = ""            # what Slack itself says it will delete, when it says so


class GroupOut(BaseModel):
    """What one group said lately without naming the person (``groups``).
    ``POST /items/actions`` ``done`` with its id puts it away until something new is said."""
    id: str
    channel_label: str
    name: str                    # "#team", or the members of a group DM
    people: list[str] = Field(default_factory=list)  # who spoke, the latest first
    messages: int = 0            # in the day up to the newest, those already seen left out
    summary: str = ""            # 2 to 4 lines; "" until it is made
    summary_until: Optional[str] = None  # the newest message the lines are about
    received_at: str             # the newest message
    url: str = ""
    source_down: bool = False
