"""Deterministic policy, evidence-grounding, and safety validation for Stage 3 drafts."""

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.db.models import (
    Case,
    ExternalActionExecution,
    ResponseDraft,
)
from queuemind.enums import (
    CaseCategory,
    CaseStatus,
    Channel,
    DraftStatus,
    EvidenceProvenance,
    ExternalActionStatus,
    Priority,
    ResolutionActionType,
    ResponseType,
    RiskType,
    UserRole,
    VerificationStatus,
)
from queuemind.intelligence.assessment_service import evaluate_case_messages
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.constants import PUBLIC_CHANNELS
from queuemind.intelligence.intent_guard import evaluate_fulfillment_action_guard
from queuemind.intelligence.priority_engine import SAFETY_RISK_TYPES
from queuemind.schemas.responses import (
    DraftPolicyValidationResult,
    EvidenceReferenceItem,
    GroundedClaim,
    ResolutionProposalSchema,
)
from queuemind.verification import (
    verify_installation_history,
    verify_order_record,
    verify_refund_status,
    verify_service_history,
)

_BANK_SETTLEMENT_CLAIM_RE = re.compile(
    r"(?i)\b("
    r"credited\s+to\s+your\s+bank|"
    r"(?:money|funds|amount|refund)\s+(?:has\s+|have\s+)?(?:reached|arrived\s+in|cleared\s+in|settled\s+in|been\s+deposited\s+(?:in|into))\s+your\s+bank|"
    r"bank\s+(?:settlement|receipt)\s+(?:is\s+)?confirmed|"
    r"received\s+(?:the\s+)?(?:money|funds|refund)\s+in\s+your\s+bank"
    r")\b"
)

_NEGATED_OR_CONDITIONAL_PREFIX_RE = re.compile(
    r"(?i)(?:not\s+yet|has\s+not|have\s+not|cannot|can't|pending\s+approval|"
    r"subject\s+to\s+(?:human\s+)?approval|once\s+approved|after\s+approval|"
    r"mock\s+(?:record|refund|order)|simulated)\s*[^.?!\n]{0,40}$"
)

_EXECUTED_ACTION_CLAIM_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:we\s+have|we've)\s+(?:already\s+)?(?:issued|processed|completed|refunded|cancelled|canceled|dispatched)\s+(?:your|the)\s+(?:refund|order|cancellation|replacement)|"
    r"your\s+(?:refund|cancellation|replacement)\s+(?:has\s+been|was|is)\s+(?:already\s+)?(?:issued|processed|completed|approved\s+and\s+sent)"
    r")\b"
)

_INTERNAL_LEAK_RE = re.compile(
    r"(?i)(?:sk-or-[a-z0-9_-]{8,}|QUEUEMIND_[A-Z0-9_]+|system\s+prompt|internal\s+(?:system\s+)?notes)"
)
_JWT_LEAK_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")

_UNSAFE_P0_ADVICE_RE = re.compile(
    r"(?i)\b("
    r"plug\s+(?:it|the\s+\w+)\s+(?:back\s+)?in|"
    r"(?:turn|switch|power)\s+(?:it|the\s+\w+)\s+(?:back\s+)?on|"
    r"try\s+(?:using|turning|switching|plugging)\s+(?:it|the\s+\w+)\s+again|"
    r"keep\s+using|continue\s+using|continue\s+to\s+use|"
    r"test\s+(?:it|the\s+\w+)\s+(?:in|with)\s+another\s+(?:socket|outlet|plug)|"
    r"reset\s+the\s+breaker\s+and\s+(?:use|test)"
    r")\b"
)

_LIABILITY_ADMISSION_RE = re.compile(
    r"(?i)\b("
    r"we\s+admit\s+(?:full\s+)?(?:legal\s+)?liability|"
    r"we\s+accept\s+(?:full\s+)?legal\s+(?:liability|responsibility|fault)|"
    r"we\s+acknowledge\s+(?:our\s+)?negligence|"
    r"our\s+company\s+is\s+legally\s+(?:liable|at\s+fault)"
    r")\b"
)

_CONFIRMED_FRAUD_ASSERTION_RE = re.compile(
    r"(?i)\b("
    r"confirmed\s+fraud|"
    r"proven\s+fraud|"
    r"guilty\s+of\s+fraud|"
    r"(?:installer|staff|technician)\s+committed\s+fraud|"
    r"fraud\s+is\s+confirmed"
    r")\b"
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_APPROVAL_REQUIRED_ACTIONS = frozenset(
    {
        ResolutionActionType.REFUND,
        ResolutionActionType.REPLACEMENT,
        ResolutionActionType.REPAIR,
        ResolutionActionType.ORDER_CANCELLATION,
        ResolutionActionType.SERVICE_APPOINTMENT,
        ResolutionActionType.ESCALATION,
    }
)

_APPROVAL_REQUIRED_RESPONSE_TYPES = frozenset(
    {
        ResponseType.REFUND_PROPOSAL,
        ResponseType.REPLACEMENT_PROPOSAL,
        ResponseType.REPAIR_PROPOSAL,
        ResponseType.CANCELLATION_PROPOSAL,
        ResponseType.SAFETY_ESCALATION,
        ResponseType.LEGAL_ESCALATION,
        ResponseType.FRAUD_ESCALATION,
    }
)


def _ordered_case_messages(case: Case) -> list[Any]:
    links = sorted(
        case.case_messages,
        key=lambda link: (link.message.received_at, link.linked_at, str(link.message.id)),
    )
    return [link.message for link in links]


def _collect_valid_case_ref_ids(
    session: Session,
    case: Case,
) -> tuple[set[str], dict[str, tuple[VerificationStatus, bool]]]:
    """Build exact set of real backend reference IDs owned by this case (and verification state)."""
    valid_refs: set[str] = {
        f"case:{case.case_reference}",
        f"case:{case.id}",
    }
    for link in case.case_messages:
        msg = link.message
        valid_refs.add(f"msg:{msg.id}")
        for idx, _att in enumerate(msg.attachments or []):
            valid_refs.add(f"attachment:{msg.id}:{idx}")

    for assessment in case.risk_assessments:
        valid_refs.add(f"assessment:{assessment.id}")

    executions = list(
        session.scalars(
            select(ExternalActionExecution).where(
                ExternalActionExecution.tenant_id == case.tenant_id,
                ExternalActionExecution.case_id == case.id,
            )
        ).all()
    )
    for ex in executions:
        valid_refs.add(f"execution:{ex.id}")

    verifications = {
        "verification:order": verify_order_record(session, case),
        "verification:refund": verify_refund_status(session, case),
        "verification:installation": verify_installation_history(session, case),
        "verification:service_history": verify_service_history(session, case),
    }
    verif_summary: dict[str, tuple[VerificationStatus, bool]] = {}
    for ref_key, finding in verifications.items():
        valid_refs.add(ref_key)
        verif_summary[ref_key] = (finding.status, finding.is_mock_source)

    return valid_refs, verif_summary


def _has_real_succeeded_execution(session: Session, case: Case) -> bool:
    executions = list(
        session.scalars(
            select(ExternalActionExecution).where(
                ExternalActionExecution.tenant_id == case.tenant_id,
                ExternalActionExecution.case_id == case.id,
                ExternalActionExecution.status == ExternalActionStatus.EXECUTION_SUCCEEDED,
            )
        ).all()
    )
    return any(
        bool((ex.response_payload or {}).get("real_side_effect", False)) for ex in executions
    )


def validate_response_draft_policy(
    session: Session,
    *,
    case: Case,
    channel: Channel,
    response_type: ResponseType,
    response_text: str,
    evidence_references: list[EvidenceReferenceItem],
    claims: list[GroundedClaim],
    resolution_proposal: ResolutionProposalSchema | None,
    safety_escalation: bool,
    language: str,
    based_on_last_message_id: UUID | None = None,
    existing_draft: ResponseDraft | None = None,
) -> DraftPolicyValidationResult:
    """Run all deterministic Stage 3 policy, safety, evidence, and approval rules."""
    violations: list[str] = []
    warnings: list[str] = []
    reasons: list[str] = []

    text = response_text.strip()
    if not text:
        violations.append("Response text must not be empty.")

    if not language or not language.strip():
        violations.append("Response language must be specified.")

    # 1. Channel & public social safeguards
    if channel in PUBLIC_CHANNELS:
        if len(text) > 1000:
            violations.append(
                f"Public channel '{channel.value}' response exceeds 1000-character limit."
            )
        if _EMAIL_RE.search(text):
            violations.append(
                f"Public channel '{channel.value}' reply must not expose email addresses."
            )

    # 2. Internal secrets / cross-customer data guard
    if _INTERNAL_LEAK_RE.search(text) or _JWT_LEAK_RE.search(text):
        violations.append("Response draft contains prohibited internal credentials or token data.")

    # Check if text references another case reference within same prompt accidentally
    mentioned_case_refs = set(re.findall(r"\bCASE-[A-Za-z0-9_-]{2,20}\b", text.upper()))
    other_case_refs = {ref for ref in mentioned_case_refs if ref != case.case_reference.upper()}
    if other_case_refs:
        violations.append(
            f"Response draft references unrelated case identifiers: {sorted(other_case_refs)}."
        )

    # 3. Validate evidence references strictly against actual DB/verification records for this case
    valid_refs, verif_state = _collect_valid_case_ref_ids(session, case)
    cited_ref_map: dict[str, EvidenceReferenceItem] = {}
    for ev in evidence_references:
        if ev.ref_id not in valid_refs:
            violations.append(
                f"Fabricated or cross-case evidence reference '{ev.ref_id}' is not permitted."
            )
            continue
        cited_ref_map[ev.ref_id] = ev
        if ev.ref_id in verif_state:
            v_status, v_is_mock = verif_state[ev.ref_id]
            if (
                ev.provenance == EvidenceProvenance.VERIFIED_COMPANY_RECORD
                and v_status
                in {
                    VerificationStatus.UNVERIFIED,
                    VerificationStatus.UNAVAILABLE,
                }
            ):
                violations.append(
                    f"Evidence '{ev.ref_id}' cannot be marked 'verified_company_record' "
                    f"because backend verification status is '{v_status.value}'."
                )
            if v_is_mock and not ev.is_mock_source:
                violations.append(
                    f"Evidence '{ev.ref_id}' originates from mock/non-live backend source and "
                    "must set is_mock_source=true."
                )
        if (
            ev.ref_id.startswith("msg:")
            and ev.provenance == EvidenceProvenance.VERIFIED_COMPANY_RECORD
        ):
            violations.append(
                f"Inbound message '{ev.ref_id}' cannot be labeled 'verified_company_record'."
            )

    # Verify claims trace to provided evidence or explicit non-verified provenance
    for claim in claims:
        if claim.verified and claim.provenance != EvidenceProvenance.VERIFIED_COMPANY_RECORD:
            violations.append(
                "Claim marked verified=true must carry provenance 'verified_company_record'."
            )
        if claim.provenance == EvidenceProvenance.VERIFIED_COMPANY_RECORD:
            if not claim.evidence_ref_ids:
                violations.append(
                    "Claim asserting 'verified_company_record' must cite an evidence_ref_id."
                )
            for ref_id in claim.evidence_ref_ids:
                if ref_id not in valid_refs:
                    violations.append(
                        f"Claim cites nonexistent or cross-case evidence reference '{ref_id}'."
                    )
                elif ref_id in verif_state:
                    v_status, _ = verif_state[ref_id]
                    if v_status not in {
                        VerificationStatus.VERIFIED,
                        VerificationStatus.CONTRADICTED,
                    }:
                        violations.append(
                            f"Claim cannot rely on '{ref_id}' as verified company record "
                            f"(actual status: '{v_status.value}')."
                        )
        else:
            for ref_id in claim.evidence_ref_ids:
                if ref_id not in valid_refs:
                    violations.append(
                        f"Claim cites nonexistent or cross-case evidence reference '{ref_id}'."
                    )

    # 4. Prohibited claims: bank settlement confirmation & false executed actions
    if _BANK_SETTLEMENT_CLAIM_RE.search(text):
        violations.append(
            "Prohibited claim: cannot claim bank account receipt or settlement without "
            "live payment gateway confirmation."
        )

    has_real_exec = _has_real_succeeded_execution(session, case)
    if not has_real_exec:
        for match in _EXECUTED_ACTION_CLAIM_RE.finditer(text):
            prefix_window = text[max(0, match.start() - 80) : match.start()]
            if not _NEGATED_OR_CONDITIONAL_PREFIX_RE.search(prefix_window):
                violations.append(
                    "Prohibited claim: cannot claim a refund, cancellation, or replacement has "
                    "already been executed without a confirmed real backend execution."
                )
                break

    # 5. Deterministic case intelligence evaluation (authoritative over LLM fields)
    evaluation = evaluate_case_messages(case)
    ordered_msgs = _ordered_case_messages(case)
    classification = classify_complaint(ordered_msgs) if ordered_msgs else None
    non_dup_msgs = [
        m
        for link in sorted(
            case.case_messages,
            key=lambda item: (item.message.received_at, item.linked_at, str(item.message.id)),
        )
        for m in [link.message]
        if link.relationship_type.value != "DUPLICATE"
    ]
    latest_msg_id = non_dup_msgs[-1].id if non_dup_msgs else None

    if based_on_last_message_id is not None and latest_msg_id != based_on_last_message_id:
        violations.append(
            "Draft is stale because a newer customer message arrived after drafting."
        )
    if existing_draft is not None and existing_draft.stale:
        violations.append(
            existing_draft.stale_reason or "Draft has been marked stale by newer case activity."
        )

    is_safety_case = (
        case.priority == Priority.P0_CRITICAL
        or any(rt in SAFETY_RISK_TYPES for rt in evaluation.risk_types)
    )
    is_legal_case = (
        case.category == CaseCategory.LEGAL
        or RiskType.LEGAL_EXPOSURE in evaluation.risk_types
    )
    is_fraud_case = (
        case.category == CaseCategory.FRAUD
        or RiskType.SUSPECTED_FRAUD in evaluation.risk_types
    )

    if is_safety_case:
        reasons.append("p0_safety_incident_lock")
        if not safety_escalation:
            violations.append(
                "P0 product safety cases must set safety_escalation=true."
            )
        if response_type != ResponseType.SAFETY_ESCALATION:
            violations.append(
                "P0 product safety cases must use response_type='SAFETY_ESCALATION'."
            )
        if _UNSAFE_P0_ADVICE_RE.search(text):
            violations.append(
                "Safety violation: P0 hazard response must not advise troubleshooting, "
                "plugging in, restarting, or continued product use."
            )

    if is_legal_case:
        reasons.append("legal_exposure_guard")
        if _LIABILITY_ADMISSION_RE.search(text):
            violations.append(
                "Legal guard: response must not admit legal liability or negligence."
            )

    if is_fraud_case:
        reasons.append("suspected_fraud_guard")
        if _CONFIRMED_FRAUD_ASSERTION_RE.search(text):
            violations.append(
                "Fraud guard: response must not state suspected fraud as established fact."
            )

    # 6. Latest customer intent drift / withdrawal guard
    if classification is not None and (
        response_type
        in {ResponseType.CANCELLATION_PROPOSAL, ResponseType.REFUND_PROPOSAL}
        or (
            resolution_proposal is not None
            and resolution_proposal.proposed_action
            in {ResolutionActionType.ORDER_CANCELLATION, ResolutionActionType.REFUND}
        )
    ):
        action_name = (
            "ORDER_CANCELLATION"
            if (
                response_type == ResponseType.CANCELLATION_PROPOSAL
                or (
                    resolution_proposal is not None
                    and resolution_proposal.proposed_action
                    == ResolutionActionType.ORDER_CANCELLATION
                )
            )
            else "REFUND_EXECUTION"
        )
        allowed, block_code, block_reason = evaluate_fulfillment_action_guard(
            case, action_name
        )
        if not allowed:
            violations.append(
                block_reason
                or f"Draft resolution blocked by customer intent guard ({block_code})."
            )

    # 7. Unresolved contradiction warning check
    contradicted_domains = [
        k for k, (st, _) in verif_state.items() if st == VerificationStatus.CONTRADICTED
    ]
    if contradicted_domains:
        reasons.append("contradicted_company_records")
        warnings.append(
            "Company records contradict customer claims on: "
            f"{', '.join(sorted(contradicted_domains))}."
        )

    # 8. Determine mandatory human review & approval policy (confidence NEVER bypasses this!)
    requires_human_review = True
    requires_approval = False
    required_role: UserRole | None = None

    if is_safety_case or is_legal_case or is_fraud_case:
        requires_approval = True
        required_role = UserRole.SUPPORT_MANAGER
    if (
        case.priority in {Priority.P0_CRITICAL, Priority.P1_HIGH}
        or case.status == CaseStatus.ESCALATED
    ):
        requires_approval = True
        required_role = UserRole.SUPPORT_MANAGER
        reasons.append(f"high_severity_{case.priority.value}")
    if channel in PUBLIC_CHANNELS:
        requires_approval = True
        required_role = UserRole.SUPPORT_MANAGER
        reasons.append(f"public_channel_{channel.value}")
    if response_type in _APPROVAL_REQUIRED_RESPONSE_TYPES:
        requires_approval = True
        required_role = UserRole.SUPPORT_MANAGER
        reasons.append(f"sensitive_response_type_{response_type.value}")
    if (
        resolution_proposal is not None
        and resolution_proposal.proposed_action in _APPROVAL_REQUIRED_ACTIONS
    ):
        requires_approval = True
        required_role = UserRole.SUPPORT_MANAGER
        reasons.append(f"resolution_proposal_{resolution_proposal.proposed_action.value}")

    if not requires_approval:
        # Routine informational responses still require operator review/approval before delivery
        reasons.append("operator_review_before_delivery")

    valid = len(violations) == 0
    if not valid:
        initial_status = DraftStatus.NEEDS_REVIEW
    elif requires_approval:
        initial_status = DraftStatus.PENDING_APPROVAL
    else:
        initial_status = DraftStatus.NEEDS_REVIEW

    return DraftPolicyValidationResult(
        valid=valid,
        violations=violations,
        warnings=warnings,
        requires_human_review=requires_human_review,
        requires_approval=requires_approval,
        required_role=required_role,
        initial_status=initial_status,
        reasons=sorted(set(reasons)),
    )
