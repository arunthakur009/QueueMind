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


class RiskType(StrEnum):
    """Structured risk signals detected independently of complaint category."""

    ELECTRICAL_HAZARD = "ELECTRICAL_HAZARD"
    FIRE_HAZARD = "FIRE_HAZARD"
    PHYSICAL_INJURY = "PHYSICAL_INJURY"
    PRODUCT_SAFETY = "PRODUCT_SAFETY"
    LEGAL_EXPOSURE = "LEGAL_EXPOSURE"
    SUSPECTED_FRAUD = "SUSPECTED_FRAUD"
    FINANCIAL_DISPUTE = "FINANCIAL_DISPUTE"
    PUBLIC_REPUTATION = "PUBLIC_REPUTATION"
    REPEATED_UNRESOLVED_COMPLAINT = "REPEATED_UNRESOLVED_COMPLAINT"
    DELIVERY_DELAY = "DELIVERY_DELAY"
    PRODUCT_FAILURE = "PRODUCT_FAILURE"


class EvidenceSource(StrEnum):
    """Origin of a piece of assessment evidence."""

    CUSTOMER_MESSAGE = "customer_message"
    COMPANY_RECORD = "company_record"
    SYSTEM_INFERENCE = "system_inference"
    ATTACHMENT_METADATA = "attachment_metadata"


class UserRole(StrEnum):
    """Authenticated API role for RBAC enforcement."""

    SUPPORT_AGENT = "support_agent"
    SUPPORT_MANAGER = "support_manager"
    OPS_LEAD = "ops_lead"
    ADMIN = "admin"


class ExternalActionStatus(StrEnum):
    """Lifecycle status of an external side-effecting adapter execution."""

    EXECUTION_INITIATED = "EXECUTION_INITIATED"
    EXECUTION_SUCCEEDED = "EXECUTION_SUCCEEDED"
    EXECUTION_FAILED = "EXECUTION_FAILED"


class SupportTeam(StrEnum):
    """Supported operational assignment teams."""

    TRIAGE = "triage"
    SAFETY_ESCALATION = "safety_escalation"
    LEGAL_COMPLIANCE = "legal_compliance"
    FRAUD_RISK = "fraud_risk"
    PRODUCT_SUPPORT = "product_support"
    ORDERS_FULFILLMENT = "orders_fulfillment"
    REFUNDS_BILLING = "refunds_billing"


class VerificationType(StrEnum):
    """Read-only company record verification domains."""

    ORDER = "order"
    REFUND = "refund"
    INSTALLATION = "installation"
    SERVICE_HISTORY = "service_history"


class VerificationStatus(StrEnum):
    """Outcome distinguishing verified, contradicted, unverified, and unavailable evidence."""

    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    UNVERIFIED = "unverified"
    UNAVAILABLE = "unavailable"


class InboundEventStatus(StrEnum):
    """Lifecycle status of an inbound webhook or channel intake receipt."""

    RECEIVED = "RECEIVED"
    PROCESSED = "PROCESSED"
    DUPLICATE = "DUPLICATE"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class ResponseType(StrEnum):
    """Categorized purpose of a customer-facing response draft."""

    ACKNOWLEDGEMENT = "ACKNOWLEDGEMENT"
    INFORMATION_REQUEST = "INFORMATION_REQUEST"
    TROUBLESHOOTING_GUIDANCE = "TROUBLESHOOTING_GUIDANCE"
    STATUS_UPDATE = "STATUS_UPDATE"
    APOLOGY_AND_EXPLANATION = "APOLOGY_AND_EXPLANATION"
    REFUND_PROPOSAL = "REFUND_PROPOSAL"
    REPLACEMENT_PROPOSAL = "REPLACEMENT_PROPOSAL"
    REPAIR_PROPOSAL = "REPAIR_PROPOSAL"
    CANCELLATION_PROPOSAL = "CANCELLATION_PROPOSAL"
    SAFETY_ESCALATION = "SAFETY_ESCALATION"
    LEGAL_ESCALATION = "LEGAL_ESCALATION"
    FRAUD_ESCALATION = "FRAUD_ESCALATION"


class ResolutionActionType(StrEnum):
    """Structured non-executing resolution action proposed by the agent."""

    REFUND = "REFUND"
    REPLACEMENT = "REPLACEMENT"
    REPAIR = "REPAIR"
    ORDER_CANCELLATION = "ORDER_CANCELLATION"
    TECHNICAL_TROUBLESHOOTING = "TECHNICAL_TROUBLESHOOTING"
    SERVICE_APPOINTMENT = "SERVICE_APPOINTMENT"
    ESCALATION = "ESCALATION"
    REQUEST_ADDITIONAL_INFO = "REQUEST_ADDITIONAL_INFO"


class EvidenceProvenance(StrEnum):
    """Source classification preventing conflation of claims, inferences, and records."""

    VERIFIED_COMPANY_RECORD = "verified_company_record"
    CUSTOMER_REPORTED = "customer_reported"
    UNVERIFIED_EXTERNAL_CLAIM = "unverified_external_claim"
    AI_INFERENCE = "ai_inference"
    MISSING_INFORMATION = "missing_information"


class CustomerSentiment(StrEnum):
    """Customer communication posture observed on the case."""

    CALM = "CALM"
    CONCERNED = "CONCERNED"
    FRUSTRATED = "FRUSTRATED"
    ANGRY = "ANGRY"
    URGENT_DISTRESS = "URGENT_DISTRESS"


class DraftStatus(StrEnum):
    """Persistent approval-gated lifecycle states for customer response drafts."""

    GENERATED = "GENERATED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EDITED = "EDITED"
    READY_FOR_DELIVERY = "READY_FOR_DELIVERY"
    SENT = "SENT"
    DELIVERY_FAILED = "DELIVERY_FAILED"
    SUPERSEDED = "SUPERSEDED"


class DeliveryStatus(StrEnum):
    """Simulated or live delivery attempt status for an approved response draft."""

    DELIVERY_INITIATED = "DELIVERY_INITIATED"
    DELIVERY_SUCCEEDED = "DELIVERY_SUCCEEDED"
    DELIVERY_FAILED = "DELIVERY_FAILED"
