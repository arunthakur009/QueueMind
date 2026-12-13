"""Deterministic inbound complaint ingestion, identity resolution, and case linking."""

from queuemind.ingestion.service import (
    IngestionResult,
    MatchConfidence,
    ingest_complaint_message,
)

__all__ = [
    "IngestionResult",
    "MatchConfidence",
    "ingest_complaint_message",
]
