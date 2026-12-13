"""Deterministic complaint classifier."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from queuemind.enums import CaseCategory, Channel, EvidenceSource
from queuemind.intelligence.constants import as_utc
from queuemind.intelligence.rules import (
    CATEGORY_RULES,
    CONFLICTING_INTENT_RULES,
    INTENT_WITHDRAWAL_RULES,
    SENTIMENT_RULES,
    SIMPLE_TROUBLESHOOTING_RULES,
    find_category_matches,
    find_matches,
)


class MessageLike(Protocol):
    """Structural protocol for ORM ComplaintMessage or lightweight test objects."""

    id: UUID | None
    channel: Channel | str
    raw_text: str
    received_at: datetime
    metadata_: dict[str, Any]
    attachments: list[dict[str, Any]]


@dataclass
class ClassificationResult:
    """Output of the deterministic complaint classifier."""

    category: CaseCategory
    confidence: float
    evidence: list[dict[str, Any]] = field(default_factory=list)
    sentiment_markers: list[str] = field(default_factory=list)
    latest_customer_request: str | None = None
    previous_requests: list[str] = field(default_factory=list)
    intent_withdrawn: bool = False
    conflicting_intent: bool = False


def _get_message_text(msg: Any) -> str:
    raw = getattr(msg, "raw_text", "") or ""
    return raw.strip() if isinstance(raw, str) else ""


def _get_attachments(msg: Any) -> list[dict[str, Any]]:
    att = getattr(msg, "attachments", None)
    return att if isinstance(att, list) else []


def _classify_single_text(
    text: str, attachments: list[dict[str, Any]]
) -> tuple[CaseCategory, float, list[tuple[CaseCategory, str, EvidenceSource]]]:
    """Classify a single message's text + attachment metadata."""
    if not text and not attachments:
        return CaseCategory.GENERAL, 0.2, []

    hits: dict[CaseCategory, list[tuple[str, EvidenceSource]]] = {}

    for cat in CATEGORY_RULES:
        matched = find_category_matches(text, cat)
        if matched:
            hits[cat] = [(label, EvidenceSource.CUSTOMER_MESSAGE) for label in matched]

    for att in attachments:
        if isinstance(att, dict) and att.get("type") == "legal_notice":
            hits.setdefault(CaseCategory.LEGAL, []).append(
                ("legal_notice attachment", EvidenceSource.ATTACHMENT_METADATA)
            )

    # Simple remote/battery troubleshooting should route to GENERAL unless safety/legal/fraud
    if (
        CaseCategory.PRODUCT_DEFECT in hits
        and find_matches(text, SIMPLE_TROUBLESHOOTING_RULES)
        and CaseCategory.PRODUCT_SAFETY not in hits
        and CaseCategory.LEGAL not in hits
        and CaseCategory.FRAUD not in hits
    ):
        trouble_labels = find_matches(text, SIMPLE_TROUBLESHOOTING_RULES)
        return (
            CaseCategory.GENERAL,
            0.75,
            [
                (CaseCategory.GENERAL, lbl, EvidenceSource.CUSTOMER_MESSAGE)
                for lbl in trouble_labels
            ],
        )

    # Precedence order for a single message
    precedence = (
        CaseCategory.PRODUCT_SAFETY,
        CaseCategory.LEGAL,
        CaseCategory.FRAUD,
        CaseCategory.CANCELLATION,
        CaseCategory.REFUND,
        CaseCategory.DELIVERY,
        CaseCategory.PRODUCT_DEFECT,
        CaseCategory.INSTALLATION,
    )
    for cat in precedence:
        if cat in hits:
            evidence_tuples = [(cat, lbl, src) for lbl, src in hits[cat]]
            confidence = min(0.98, 0.65 + 0.12 * len(evidence_tuples))
            return cat, round(confidence, 2), evidence_tuples

    return CaseCategory.GENERAL, 0.35, []


def classify_complaint(messages: Sequence[Any]) -> ClassificationResult:
    """Classify a single message or chronological sequence of case messages.

    For consolidated cases (e.g., delivery complaint followed by cancellation),
    safety/legal/fraud across any message takes precedence; otherwise the latest
    non-empty message's clear intent determines the current primary category.
    """
    ordered = sorted(
        messages,
        key=lambda m: as_utc(getattr(m, "received_at", None)),
    )

    non_empty = [m for m in ordered if _get_message_text(m) or _get_attachments(m)]
    if not non_empty:
        return ClassificationResult(
            category=CaseCategory.GENERAL,
            confidence=0.2,
            evidence=[],
            sentiment_markers=[],
            latest_customer_request=None,
        )

    latest_msg = non_empty[-1]
    latest_text = _get_message_text(latest_msg)

    per_msg_results: list[
        tuple[Any, CaseCategory, float, list[tuple[CaseCategory, str, EvidenceSource]]]
    ] = []
    all_sentiment: list[str] = []

    for msg in non_empty:
        text = _get_message_text(msg)
        atts = _get_attachments(msg)
        cat, conf, ev = _classify_single_text(text, atts)
        per_msg_results.append((msg, cat, conf, ev))
        for marker in find_matches(text, SENTIMENT_RULES):
            if marker not in all_sentiment:
                all_sentiment.append(marker)

    previous_requests = [_get_message_text(m) for m in non_empty[:-1] if _get_message_text(m)]
    latest_withdrawn = bool(find_matches(latest_text, INTENT_WITHDRAWAL_RULES))
    latest_conflict_phrase = bool(find_matches(latest_text, CONFLICTING_INTENT_RULES))
    prior_had_cancel_or_refund = any(
        cat in (CaseCategory.CANCELLATION, CaseCategory.REFUND)
        for _, cat, _, _ in per_msg_results[:-1]
    )

    # High-priority categories (safety, legal, fraud) across any message win
    selected_cat: CaseCategory | None = None
    selected_conf = 0.35
    for high_cat in (CaseCategory.PRODUCT_SAFETY, CaseCategory.LEGAL, CaseCategory.FRAUD):
        matches = [r for r in per_msg_results if r[1] == high_cat]
        if matches:
            selected_cat = high_cat
            selected_conf = max(r[2] for r in matches)
            break

    # Otherwise, use the latest message's category if non-GENERAL (or when intent was withdrawn),
    # else fall back to earlier non-GENERAL context.
    if selected_cat is None:
        _, latest_cat, latest_conf, _ = per_msg_results[-1]
        if latest_cat != CaseCategory.GENERAL or len(per_msg_results) == 1 or latest_withdrawn:
            selected_cat = latest_cat
            selected_conf = (
                0.75
                if (latest_withdrawn and latest_cat == CaseCategory.GENERAL)
                else latest_conf
            )
        else:
            non_general = [r for r in per_msg_results if r[1] != CaseCategory.GENERAL]
            if non_general:
                selected_cat = non_general[-1][1]
                selected_conf = non_general[-1][2]
            else:
                selected_cat = CaseCategory.GENERAL
                selected_conf = latest_conf

    cross_msg_conflict = False
    if len(per_msg_results) > 1:
        latest_cat_only = per_msg_results[-1][1]
        if latest_withdrawn and prior_had_cancel_or_refund:
            cross_msg_conflict = True
        elif (
            prior_had_cancel_or_refund
            and latest_cat_only
            in (
                CaseCategory.DELIVERY,
                CaseCategory.INSTALLATION,
                CaseCategory.PRODUCT_DEFECT,
            )
            and (
                latest_conflict_phrase
                or latest_cat_only in (CaseCategory.DELIVERY, CaseCategory.INSTALLATION)
            )
        ):
            cross_msg_conflict = True

    conflicting_intent = latest_conflict_phrase or cross_msg_conflict

    evidence: list[dict[str, Any]] = []
    for msg, _, _, ev_list in per_msg_results:
        msg_id = getattr(msg, "id", None)
        for ev_cat, lbl, src in ev_list:
            evidence.append(
                {
                    "text": lbl,
                    "category": ev_cat.value,
                    "source": src.value,
                    **({"message_id": str(msg_id)} if msg_id is not None else {}),
                }
            )

    return ClassificationResult(
        category=selected_cat,
        confidence=selected_conf,
        evidence=evidence,
        sentiment_markers=all_sentiment,
        latest_customer_request=latest_text or None,
        previous_requests=previous_requests,
        intent_withdrawn=latest_withdrawn,
        conflicting_intent=conflicting_intent,
    )
