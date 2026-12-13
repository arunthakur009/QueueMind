"""Multi-channel inbound complaint intake adapters and canonical normalization contracts."""

from queuemind.intake.attachments import validate_and_normalize_attachments
from queuemind.intake.contracts import InboundChannelAdapter, NormalizedInboundMessage
from queuemind.intake.email import InboundEmailAdapter
from queuemind.intake.errors import (
    IntakeAuthError,
    IntakeError,
    IntakeUnconfiguredError,
    IntakeValidationError,
)
from queuemind.intake.instagram import InstagramWebhookAdapter
from queuemind.intake.security import (
    TrustedIdentityContext,
    issue_unverified_identity,
    issue_verified_identity,
    issue_webchat_token,
    verify_webchat_token,
)
from queuemind.intake.service import (
    IntakeAcceptanceItem,
    process_normalized_messages,
    reconcile_stuck_received_events,
)
from queuemind.intake.webchat import WebChatIntakeAdapter
from queuemind.intake.x_adapter import XWebhookAdapter

__all__ = [
    "InboundChannelAdapter",
    "InboundEmailAdapter",
    "InstagramWebhookAdapter",
    "IntakeAcceptanceItem",
    "IntakeAuthError",
    "IntakeError",
    "IntakeUnconfiguredError",
    "IntakeValidationError",
    "NormalizedInboundMessage",
    "TrustedIdentityContext",
    "WebChatIntakeAdapter",
    "XWebhookAdapter",
    "issue_unverified_identity",
    "issue_verified_identity",
    "issue_webchat_token",
    "process_normalized_messages",
    "reconcile_stuck_received_events",
    "validate_and_normalize_attachments",
    "verify_webchat_token",
]
