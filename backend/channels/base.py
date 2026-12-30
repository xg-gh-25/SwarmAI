"""Base classes and data models for channel adapters.

Core types: InboundMessage, OutboundMessage, ChannelAdapter, PermissionTier,
SenderIdentity.  Permission tiers enforce what each sender can do through
the channel — the agent receives this in channel_context and MUST respect it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Callable, Any, Awaitable

# Attachment types
ATTACH_TYPE_IMAGE = "image"
ATTACH_TYPE_FILE = "file"

# Max single attachment size (20 MB)
MAX_ATTACHMENT_SIZE = 20 * 1024 * 1024


# ---------------------------------------------------------------------------
# Permission tiers — the authorization model for channel messages
# ---------------------------------------------------------------------------

class PermissionTier(str, Enum):
    """What a sender is allowed to do through the channel.

    Tiers are hierarchical: OWNER > TRUSTED > PUBLIC.  The agent receives
    the tier as a string in ``channel_context["sender_permission_tier"]``
    and MUST enforce its constraints.

    OWNER:   Full access.  Can read/write files, execute system commands,
             send messages as XG, access private data.
    TRUSTED: Knowledge access.  Can ask questions, get explanations,
             request research.  Cannot access files, execute system
             commands, or trigger external actions.
    PUBLIC:  Public knowledge only.  Can discuss general topics.  No access
             to workspace, files, memory, or any private data.
    """
    OWNER = "owner"
    TRUSTED = "trusted"
    PUBLIC = "public"


@dataclass
class SenderIdentity:
    """Resolved identity of a channel message sender.

    Attached to channel_context so the agent knows exactly WHO is talking
    and WHAT they're allowed to do.  This is the single source of truth
    for authorization — the agent must never infer identity from message
    content or conversation history.
    """
    external_id: str
    display_name: str
    permission_tier: PermissionTier
    is_owner: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "external_id": self.external_id,
            "display_name": self.display_name,
            "permission_tier": self.permission_tier.value,
            "is_owner": self.is_owner,
        }


@dataclass
class InboundMessage:
    """Normalized message from an external channel into SwarmAI."""
    channel_id: str
    external_chat_id: str
    external_sender_id: str
    external_thread_id: Optional[str] = None
    external_message_id: Optional[str] = None
    text: str = ""
    sender_display_name: Optional[str] = None
    attachments: list[dict] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class OutboundMessage:
    """Message from SwarmAI to be sent to an external channel.

    Egress redaction (Phase-0 gap G1): ``text`` is redacted for known credential
    shapes / exfiltration URLs in ``__post_init__``. This is the single structural
    chokepoint for every send site — every ``adapter.send_message`` goes through an
    ``OutboundMessage``, so no send path can bypass redaction (STEERING #1).
    """
    channel_id: str
    external_chat_id: str
    external_thread_id: Optional[str] = None
    text: str = ""

    def __post_init__(self) -> None:
        # Import locally to avoid a module-import cycle (egress_redactor is a
        # leaf; base.py is imported very early in channel bootstrap).
        if self.text:
            from channels.egress_redactor import redact_text
            self.text = redact_text(self.text)


# Type for the on_message callback: async function that takes InboundMessage
OnMessageCallback = Callable[[InboundMessage], Awaitable[None]]

# Type for the on_error callback: async function that takes (channel_id, error_message)
OnErrorCallback = Callable[[str, str], Awaitable[None]]


class ChannelAdapter(ABC):
    """Base class for channel adapters.

    Each adapter handles the translation between an external platform's
    message format and SwarmAI's internal InboundMessage/OutboundMessage.

    Lifecycle:
    1. __init__(channel_id, config, on_message) - created by gateway
    2. set_on_error(callback) - gateway registers error callback
    3. start() - begin listening for messages (long-running)
    4. send_message(outbound) - send a response back to the platform
    5. stop() - gracefully shut down

    If start() spawns a background thread, runtime failures should be
    reported via ``self._on_error(channel_id, error_message)`` so the
    gateway can update the channel status and schedule a retry.
    """

    def __init__(self, channel_id: str, config: dict, on_message: OnMessageCallback):
        self.channel_id = channel_id
        self.config = config
        self._on_message = on_message
        self._on_error: Optional[OnErrorCallback] = None
        # Owner-approval resolution callback (run_6038cd2c). Set by the gateway;
        # an adapter that supports interactive approval cards invokes it when the
        # owner clicks Allow/Deny: _on_approval(channel_id, action_id, value, clicker_id).
        self._on_approval = None

    def set_on_error(self, callback: OnErrorCallback) -> None:
        """Register a callback for reporting runtime errors to the gateway."""
        self._on_error = callback

    def set_on_approval(self, callback) -> None:
        """Register a callback for resolving owner-approval button clicks.

        Signature: ``async (channel_id, action_id, value, clicker_id) -> None``.
        Adapters without interactive-approval support simply never call it.
        """
        self._on_approval = callback

    @abstractmethod
    async def start(self) -> None:
        """Start listening for messages. Called by gateway."""
        ...

    @abstractmethod
    async def stop(self) -> None:
        """Stop listening and clean up resources."""
        ...

    @abstractmethod
    async def send_message(self, message: OutboundMessage) -> Optional[str]:
        """Send a message to the external platform.

        Returns:
            external_message_id if available, None otherwise
        """
        ...

    @abstractmethod
    async def validate_config(self) -> tuple[bool, Optional[str]]:
        """Validate the channel configuration.

        Returns:
            (is_valid, error_message)
        """
        ...

    @property
    @abstractmethod
    def channel_type(self) -> str:
        """The type identifier of this channel adapter."""
        ...

    async def update_message(
        self,
        external_chat_id: str,
        message_id: str,
        text: str,
    ) -> None:
        """Replace the content of a previously-sent message (the placeholder, as
        the work moves on)."""
