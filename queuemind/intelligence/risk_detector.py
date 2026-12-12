"""Independent risk signal detector for customer complaints."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from queuemind.enums import CaseCategory, Channel, EvidenceSource, RiskType
from queuemind.intelligence.constants import PUBLIC_CHANNELS
from queuemind.intelligence.rules import (
    CASUAL_LEGAL_RULES,
    CATEGORY_RULES,
    FORMAL_LEGAL_RULES,
    FRAUD_RULES,
    SAFETY_RISK_RULES,
    SENTIMENT_RULES,
    SIMPLE_TROUBLESHOOTING_RULES,
    VULNERABILITY_CONTEXT_RULES,
    find_category_matches,
    find_matches,
)

ORDER_NUMBER_PATTERN = re.compile(r"(?:order\s*#\s*|#)(\d{4,})", re.IGNORECASE)


@dataclass
class RiskDetectionResult:
    """Structured output from the independent risk detector."""

    risk_types: list[RiskType] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    requires_human_review: bool = False
    formal_legal_exposure: bool = False
    is_public_channel: bool = False
    follower_count: int | None = None
    sentiment_markers: list[str] = field(default_factory=list)
    has_company_mock_record: bool = False


def _safe_channel(raw_channel: Any) -> Channel | None:
    if isinstance(raw_channel, Channel):
        return raw_channel
    if isinstance(raw_channel, str):
        try:
            return Channel(raw_channel.lower())
        except ValueError:
            return None
    return None


def _safe_metadata(msg: Any) -> dict[str, Any]:
    meta = getattr(msg, "metadata_", None)
    if meta is None:
        meta = getattr(msg, "metadata", None)
    return meta if isinstance(meta, dict) else {}


def _safe_attachments(msg: Any) -> list[dict[str, Any]]:
    att = getattr(msg, "attachments", None)
    return att if isinstance(att, list) else []


def detect_risks(
    messages: Sequence[Any],
    *,
    case_order_reference: str | None = None,
    case_customer_id: Any = None,
) -> RiskDetectionResult:
    """Detect structured risk signals independently of primary category and sentiment."""
    result = RiskDetectionResult()
    seen_risks: set[RiskType] = set()
    has_order_ref = bool(case_order_reference)
    has_verified_identity = case_customer_id is not None

    def _add_risk(risk_type: RiskType) -> None:
        if risk_type not in seen_risks:
            seen_risks.add(risk_type)
            result.risk_types.append(risk_type)

    def _add_evidence(
        text: str,
        risk_type: RiskType | None,
        source: EvidenceSource,
        msg_id: Any = None,
    ) -> None:
        item: dict[str, Any] = {
            "text": text,
            "source": source.value,
        }
        if risk_type is not None:
            item["risk_type"] = risk_type.value
        if msg_id is not None:
            item["message_id"] = str(msg_id)
        result.evidence.append(item)

    for msg in messages:
        msg_id = getattr(msg, "id", None)
        raw_text = getattr(msg, "raw_text", "") or ""
        text = raw_text.strip() if isinstance(raw_text, str) else ""
        meta = _safe_metadata(msg)
        atts = _safe_attachments(msg)
        channel = _safe_channel(getattr(msg, "channel", None))

        if meta.get("order_reference") or ORDER_NUMBER_PATTERN.search(text):
            has_order_ref = True

        if getattr(msg, "customer_id", None) is not None and channel not in PUBLIC_CHANNELS:
            has_verified_identity = True
        if meta.get("identity_verified") is False:
            has_verified_identity = False

        # 1. Safety hazards
        for risk_type, rules in SAFETY_RISK_RULES.items():
            for match_label in find_matches(text, rules):
                _add_risk(risk_type)
                _add_evidence(match_label, risk_type, EvidenceSource.CUSTOMER_MESSAGE, msg_id)
                result.requires_human_review = True

        for vuln_label in find_matches(text, VULNERABILITY_CONTEXT_RULES):
            _add_evidence(
                vuln_label,
                RiskType.PRODUCT_SAFETY,
                EvidenceSource.CUSTOMER_MESSAGE,
                msg_id,
            )

        # 2. Legal exposure (formal vs casual mention)
        formal_legal = find_matches(text, FORMAL_LEGAL_RULES)
        for lbl in formal_legal:
            _add_risk(RiskType.LEGAL_EXPOSURE)
            _add_evidence(lbl, RiskType.LEGAL_EXPOSURE, EvidenceSource.CUSTOMER_MESSAGE, msg_id)
            result.formal_legal_exposure = True
            result.requires_human_review = True

        for lbl in find_matches(text, CASUAL_LEGAL_RULES):
            _add_risk(RiskType.LEGAL_EXPOSURE)
            _add_evidence(lbl, RiskType.LEGAL_EXPOSURE, EvidenceSource.CUSTOMER_MESSAGE, msg_id)
            result.requires_human_review = True

        for att in atts:
            if not isinstance(att, dict):
                continue
            if att.get("type") == "legal_notice":
                _add_risk(RiskType.LEGAL_EXPOSURE)
                _add_evidence(
                    "legal_notice attachment",
                    RiskType.LEGAL_EXPOSURE,
                    EvidenceSource.ATTACHMENT_METADATA,
                    msg_id,
                )
                result.formal_legal_exposure = True
                result.requires_human_review = True
            if (
                att.get("content_supplied") is False
                and "attachment_text" not in result.missing_information
            ):
                result.missing_information.append("attachment_text")

        # 3. Suspected fraud / staff misconduct
        for lbl in find_matches(text, FRAUD_RULES):
            _add_risk(RiskType.SUSPECTED_FRAUD)
            _add_evidence(lbl, RiskType.SUSPECTED_FRAUD, EvidenceSource.CUSTOMER_MESSAGE, msg_id)
            result.requires_human_review = True

        # 4. Financial dispute (refunds / cancellations)
        refund_matches = find_matches(text, CATEGORY_RULES[CaseCategory.REFUND])
        if refund_matches or meta.get("claimed_refund_amount") is not None:
            _add_risk(RiskType.FINANCIAL_DISPUTE)
            for lbl in refund_matches:
                _add_evidence(
                    lbl, RiskType.FINANCIAL_DISPUTE, EvidenceSource.CUSTOMER_MESSAGE, msg_id
                )

        if isinstance(meta.get("mock_company_record"), dict):
            result.has_company_mock_record = True
            refund_status = meta["mock_company_record"].get("refund_status", "present")
            _add_evidence(
                f"Company mock record: {refund_status}",
                RiskType.FINANCIAL_DISPUTE,
                EvidenceSource.COMPANY_RECORD,
                msg_id,
            )

        # 5. Delivery delay (context-aware: distinguishes physical delivery from refund delays)
        for lbl in find_category_matches(text, CaseCategory.DELIVERY):
            _add_risk(RiskType.DELIVERY_DELAY)
            _add_evidence(lbl, RiskType.DELIVERY_DELAY, EvidenceSource.CUSTOMER_MESSAGE, msg_id)

        # 6. Product failure (exclude simple remote/battery troubleshooting)
        defect_matches = find_matches(text, CATEGORY_RULES[CaseCategory.PRODUCT_DEFECT])
        is_simple_troubleshooting = bool(find_matches(text, SIMPLE_TROUBLESHOOTING_RULES))
        if defect_matches and not is_simple_troubleshooting:
            _add_risk(RiskType.PRODUCT_FAILURE)
            for lbl in defect_matches:
                _add_evidence(
                    lbl, RiskType.PRODUCT_FAILURE, EvidenceSource.CUSTOMER_MESSAGE, msg_id
                )

        # 7. Public channel exposure
        if channel in PUBLIC_CHANNELS:
            result.is_public_channel = True
            _add_risk(RiskType.PUBLIC_REPUTATION)
            _add_evidence(
                f"Public complaint on {channel.value}",
                RiskType.PUBLIC_REPUTATION,
                EvidenceSource.SYSTEM_INFERENCE,
                msg_id,
            )
            fc = meta.get("follower_count")
            if isinstance(fc, int) and fc >= 0:
                result.follower_count = max(result.follower_count or 0, fc)

        # 8. Contextual sentiment (never drives priority)
        for marker in find_matches(text, SENTIMENT_RULES):
            if marker not in result.sentiment_markers:
                result.sentiment_markers.append(marker)

    # 9. Repeated unresolved complaint
    if len(messages) > 1:
        _add_risk(RiskType.REPEATED_UNRESOLVED_COMPLAINT)
        _add_evidence(
            f"Multiple messages ({len(messages)}) in consolidated case history",
            RiskType.REPEATED_UNRESOLVED_COMPLAINT,
            EvidenceSource.SYSTEM_INFERENCE,
        )

    # 10. Missing information tracking
    if not has_order_ref:
        result.missing_information.append("order_reference")
    if not has_verified_identity:
        result.missing_information.append("verified_customer_identity")
    if any(
        rt in seen_risks
        for rt in (
            RiskType.ELECTRICAL_HAZARD,
            RiskType.FIRE_HAZARD,
            RiskType.PRODUCT_SAFETY,
            RiskType.PRODUCT_FAILURE,
        )
    ):
        result.missing_information.append("product_model")

    return result
