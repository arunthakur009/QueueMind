"""Domain enumerations for QueueMind."""

from enum import StrEnum


class Channel(StrEnum):
    """Supported inbound complaint channels."""

    EMAIL = "email"
    WEBSITE_CHAT = "website_chat"
    INSTAGRAM = "instagram"
    X = "x"


class Priority(StrEnum):
    """Case and risk assessment priority levels."""

    P0_CRITICAL = "P0_CRITICAL"
    P1_HIGH = "P1_HIGH"
    P2_ELEVATED = "P2_ELEVATED"
    P3_NORMAL = "P3_NORMAL"
    P4_LOW = "P4_LOW"
    UNCLASSIFIED = "UNCLASSIFIED"


class CaseStatus(StrEnum):
    """Lifecycle status of a consolidated support case."""

    NEW = "NEW"
    TRIAGED = "TRIAGED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    AWAITING_CUSTOMER = "AWAITING_CUSTOMER"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    ESCALATED = "ESCALATED"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class CaseCategory(StrEnum):
    """Primary issue category for a support case."""

    PRODUCT_SAFETY = "PRODUCT_SAFETY"
    PRODUCT_DEFECT = "PRODUCT_DEFECT"
    DELIVERY = "DELIVERY"
    REFUND = "REFUND"
    CANCELLATION = "CANCELLATION"
    INSTALLATION = "INSTALLATION"
    LEGAL = "LEGAL"
    FRAUD = "FRAUD"
    GENERAL = "GENERAL"


class RelationshipType(StrEnum):
    """Relationship between a complaint message and a consolidated case."""

    PRIMARY = "PRIMARY"
    FOLLOW_UP = "FOLLOW_UP"
    DUPLICATE = "DUPLICATE"
    CROSS_CHANNEL = "CROSS_CHANNEL"


class ApprovalStatus(StrEnum):
    """Status of a human-in-the-loop approval request."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class ActorType(StrEnum):
    """Actor category for audit log entries."""

    SYSTEM = "SYSTEM"
    HUMAN = "HUMAN"
    AGENT = "AGENT"
    SEED = "SEED"
