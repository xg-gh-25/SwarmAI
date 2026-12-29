"""What a chat's model is given, for the "What Swarm sees in this chat" panel
(docs/design/2026-12-29-what-swarm-sees.md): the response models of ``routers/tscc.py``.

Key public models:

- ``PromptPart`` / ``SystemPromptMetadata`` — the parts with their texts, and their total
- ``RecallHit`` / ``RecallSnapshot``        — what was looked up for the message
- ``SecretPlace`` / ``SecurityScanResult``  — passwords, keys and addresses in it, masked

A field that is not declared here is dropped at the response boundary (pydantic ignores
extra keys), so whatever the panel shows must have one.
"""
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field


class PromptPart(BaseModel):
    """One part of what the model is given (``core.prompt_parts``)."""

    id: str
    group: Literal["chat", "works", "you", "learned"]
    name_key: str = Field(..., description="What the UI names the part by")
    file: Optional[str] = Field(None, description="The context file it comes from, if one")
    tokens: int = 0
    text: str = Field("", description="Exactly what the model reads, secret values hidden")
    missing: bool = Field(False, description="It should be there and did not go in")
    facts: dict[str, Union[int, str]] = Field(
        default_factory=dict,
        description="Small values its line shows: a count, the Brain's name; of a context file how it is "
                    "loaded (load, titles), its version, when not whole the file's own size "
                    "(file_tokens), and when it was written since: changed, and its size now (now_tokens)")


class ProjectAgentFact(BaseModel):
    """The Brain whose Project Agent this session works under, as the chat input shows
    it (session_unit.project_agent_fact): the contract delivered to this subprocess
    with the DDD block (``pinned`` False: guidance the agent reads), or the pin a
    dispatched session's hooks enforce (``pinned`` True, with its mode)."""

    brain: str = Field(..., description="The Brain's name")
    pinned: bool = Field(False, description="True when the session is pinned and its hooks enforce the contract")
    mode: str = Field("", description="The pinned kind of work; empty when not pinned")


class SystemPromptMetadata(BaseModel):
    """Everything the model is given before the person's words, part by part. No parts:
    this chat has not run since the backend started."""

    parts: list[PromptPart] = Field(default_factory=list)
    total_tokens: int = Field(0, description="The sum of the parts' tokens")
    window: int = Field(0, description="Tokens the model can read at once; 0 when not known")
    degraded: str = Field(
        "", description="Why something is missing (e.g. 'missing_core_sections: Soul'); empty when nothing is")
    project_agent: Optional[ProjectAgentFact] = Field(
        None, description="The Brain whose Project Agent this session works under; null when none")


class RecallHit(BaseModel):
    """One thing that was looked up, whole. The real hit that fed the prompt, not a re-run."""

    kind: Literal["log", "doc", "chat", "memory"]
    title: str = Field("", description="Empty when it has none of its own")
    folder: str = Field("", description="Knowledge/ folder of a document, or 'repo' for one read in place")
    date: str = Field("", description="YYYY-MM-DD, when it is known")
    text: str = ""
    path: str = Field("", description="A file the app can open; empty when there is none")
    session_id: str = Field("", description="The chat it comes from")


class RecallSnapshot(BaseModel):
    """What was looked up for the chat's message. ``ran`` False: nothing was looked up yet;
    ``ran`` with no hits: it was, and nothing matched."""

    ran: bool = False
    keywords: list[str] = Field(default_factory=list, description="The words searched for")
    hits: list[RecallHit] = Field(default_factory=list)


class SecretPlace(BaseModel):
    """Where one password or key stands. ``value`` is masked: its first two characters."""

    part: str
    line: int = Field(..., description="1-based, in the part's text as the endpoint returns it")
    value: str


class SecurityScanResult(BaseModel):
    """``scanned`` False: there is nothing to look through yet."""

    scanned: bool = False
    secrets: list[SecretPlace] = Field(default_factory=list)
    secret_count: int = Field(0, description="Different values (one can stand in several places)")
    emails: list[str] = Field(default_factory=list, description="Different addresses, masked")
