"""Typed errors for multi-channel inbound complaint intake."""


class IntakeError(RuntimeError):
    """Base error for inbound channel intake."""


class IntakeUnconfiguredError(IntakeError):
    """Raised when a live provider webhook lacks required server-side secrets or mappings."""


class IntakeAuthError(IntakeError):
    """Raised when webhook signature, challenge token, or session token fails verification."""


class IntakeValidationError(ValueError):
    """Raised when an inbound payload or attachment violates structural or security rules."""
