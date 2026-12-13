"""Central configuration constants, weights, and thresholds for the Priority Engine."""

from dataclasses import dataclass
from datetime import UTC, datetime

from queuemind.enums import Channel


def as_utc(dt: datetime | None) -> datetime:
    """Normalize naive datetimes (e.g. SQLite or sentinel fallback) to UTC-aware."""
    if dt is None:
        return datetime.min.replace(tzinfo=UTC)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@dataclass(frozen=True)
class ScoringWeights:
    """Configurable weighted scoring factors (must sum to 1.0)."""

    risk_severity: float = 0.30
    customer_impact: float = 0.25
    time_sensitivity: float = 0.20
    unresolved_history: float = 0.15
    public_exposure: float = 0.10

    def __post_init__(self) -> None:
        total = (
            self.risk_severity
            + self.customer_impact
            + self.time_sensitivity
            + self.unresolved_history
            + self.public_exposure
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Scoring weights must sum to 1.0, got {total:.4f}")


@dataclass(frozen=True)
class PriorityThresholds:
    """Normalized 0-100 score thresholds for non-override priority mapping."""

    p1_min: float = 80.0
    p2_min: float = 60.0
    p3_min: float = 30.0


DEFAULT_WEIGHTS = ScoringWeights()
DEFAULT_THRESHOLDS = PriorityThresholds()

PUBLIC_CHANNELS: frozenset[Channel] = frozenset({Channel.INSTAGRAM, Channel.X})
HIGH_EXPOSURE_FOLLOWER_THRESHOLD = 10_000
