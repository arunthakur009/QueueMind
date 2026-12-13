"""Deterministic complaint ingestion, deduplication, identity matching, and case linking."""

import hashlib
import re
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from queuemind.audit import record_audit_event
from queuemind.db.models import (
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    CustomerIdentity,
    RiskAssessment,
)
from queuemind.enums import (
    ActorType,
    CaseCategory,
    CaseStatus,
    Channel,
    Priority,
    RelationshipType,
)
from queuemind.intelligence.assessment_service import assess_case
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.constants import PUBLIC_CHANNELS, as_utc
from queuemind.intelligence.intent_guard import supersede_stale_pending_approvals
from queuemind.intelligence.risk_detector import ORDER_NUMBER_PATTERN
from queuemind.schemas.complaint import ComplaintMessageCreate

PRODUCT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bgeyser\b|\bwater\s+heater\b", re.IGNORECASE), "Geyser"),
    (re.compile(r"\bwashing\s+machine\b", re.IGNORECASE), "Washing Machine"),
    (re.compile(r"\bmixer\b|\bgrinder\b", re.IGNORECASE), "Mixer"),
    (re.compile(r"\b(?:ac\s+remote|remote)\b", re.IGNORECASE), "AC Remote"),
    (re.compile(r"\b(?:air\s+conditioner|\bac\b)\b", re.IGNORECASE), "AC"),
    (re.compile(r"\btoaster\b", re.IGNORECASE), "Toaster"),
    (re.compile(r"\bheater\b", re.IGNORECASE), "Heater"),
    (re.compile(r"\bkettle\b", re.IGNORECASE), "Kettle"),
    (re.compile(r"\brefrigerator\b|\bfridge\b", re.IGNORECASE), "Refrigerator"),
    (re.compile(r"\bblender\b", re.IGNORECASE), "Blender"),
)

_FULFILLMENT_CATEGORIES: frozenset[CaseCategory] = frozenset(
    {CaseCategory.DELIVERY, CaseCategory.CANCELLATION, CaseCategory.REFUND}
)
_HARDWARE_CATEGORIES: frozenset[CaseCategory] = frozenset(
    {CaseCategory.PRODUCT_DEFECT, CaseCategory.PRODUCT_SAFETY, CaseCategory.INSTALLATION}
)


class MatchConfidence(StrEnum):
    """Distinguishes verified identity matches from unverified handles or new customers."""

    CONFIRMED = "confirmed"
    VERIFIED_CONTACT_MATCH = "verified_contact_match"
    UNVERIFIED_HANDLE = "unverified_handle"
    NEW_UNVERIFIED = "new_unverified"


@dataclass
class IngestionResult:
    """Structured result from ingesting one inbound complaint message."""

    message: ComplaintMessage
    case: Case
    assessment: RiskAssessment
    relationship_type: RelationshipType
    match_confidence: MatchConfidence
    identity_verified: bool
    idempotent_replay: bool = False
    duplicate_of_message_id: UUID | None = None
    prior_closed_case_reference: str | None = None
    superseded_approval_ids: list[UUID] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _normalize_identifier(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return cleaned.lower() if cleaned else None


def _extract_order_reference(payload: ComplaintMessageCreate) -> str | None:
    meta_ref = payload.metadata.get("order_reference")
    if isinstance(meta_ref, str) and meta_ref.strip():
        return meta_ref.strip()
    match = ORDER_NUMBER_PATTERN.search(payload.raw_text)
    if match:
        return match.group(1)
    return None


def _extract_product_name(text: str) -> str | None:
    for pattern, label in PRODUCT_PATTERNS:
        if pattern.search(text):
            return label
    return None


def _compute_fingerprint(
    payload: ComplaintMessageCreate, order_reference: str | None
) -> str:
    ident = _normalize_identifier(payload.sender_identifier) or ""
    raw = "|".join(
        [
            payload.channel.value,
            ident,
            _normalize_text(payload.raw_text),
            (order_reference or "").strip().lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _next_case_reference(session: Session, tenant_id: UUID) -> str:
    existing_refs = session.scalars(
        select(Case.case_reference).where(Case.tenant_id == tenant_id)
    ).all()
    max_num = 0
    for ref in existing_refs:
        m = re.fullmatch(r"CASE-(\d+)", ref.strip())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"CASE-{max_num + 1:04d}"


def _resolve_customer_identity(
    session: Session,
    *,
    tenant_id: UUID,
    payload: ComplaintMessageCreate,
) -> tuple[Customer, MatchConfidence, bool, list[str]]:
    """Resolve Customer & identity status without trusting social handles or display names."""
    warnings: list[str] = []
    norm_ident = _normalize_identifier(payload.sender_identifier)
    is_public = payload.channel in PUBLIC_CHANNELS

    raw_email = payload.metadata.get("customer_email")
    email_candidate = (
        raw_email.strip().lower()
        if isinstance(raw_email, str) and raw_email.strip()
        else (
            norm_ident
            if (payload.channel == Channel.EMAIL and norm_ident and "@" in norm_ident)
            else None
        )
    )
    raw_phone = payload.metadata.get("customer_phone")
    phone_candidate = (
        raw_phone.strip() if isinstance(raw_phone, str) and raw_phone.strip() else None
    )

    # 1. Explicit customer_id scoped strictly to tenant_id
    if payload.customer_id is not None:
        explicit_customer = session.scalar(
            select(Customer)
            .options(joinedload(Customer.identities))
            .where(Customer.id == payload.customer_id, Customer.tenant_id == tenant_id)
        )
        if explicit_customer is None:
            raise ValueError(
                f"Customer '{payload.customer_id}' does not exist in tenant '{tenant_id}'."
            )
        has_verified = (
            not is_public
            and payload.metadata.get("identity_verified") is not False
            and (
                payload.metadata.get("identity_verified") is True
                or any(ident.verified for ident in explicit_customer.identities)
            )
        )
        return (
            explicit_customer,
            MatchConfidence.CONFIRMED if has_verified else MatchConfidence.UNVERIFIED_HANDLE,
            has_verified,
            warnings,
        )

    # 2. Channel + external_identifier exact lookup (strictly tenant-scoped)
    if norm_ident is not None:
        identity = session.scalar(
            select(CustomerIdentity)
            .options(joinedload(CustomerIdentity.customer))
            .where(
                CustomerIdentity.tenant_id == tenant_id,
                CustomerIdentity.channel == payload.channel,
                CustomerIdentity.external_identifier == norm_ident,
            )
        )
        if identity is not None:
            # Public social handles remain unverified unless explicitly verified in CustomerIdentity
            verified = bool(identity.verified) and not is_public
            if payload.metadata.get("identity_verified") is False:
                verified = False
            confidence = (
                MatchConfidence.CONFIRMED
                if verified
                else MatchConfidence.UNVERIFIED_HANDLE
            )
            return identity.customer, confidence, verified, warnings

    # 3. Verified email/phone lookup across private channels ONLY when identity is verified.
    # Unverified contact claims (e.g. public handles, shared household phones without auth, or
    # unauthenticated web-chat forms) must NEVER merge into an existing customer's profile/cases.
    contact_customer: Customer | None = None
    if email_candidate:
        contact_customer = session.scalar(
            select(Customer)
            .options(joinedload(Customer.identities))
            .where(Customer.tenant_id == tenant_id, Customer.email == email_candidate)
        )
    if contact_customer is None and phone_candidate:
        contact_customer = session.scalar(
            select(Customer)
            .options(joinedload(Customer.identities))
            .where(Customer.tenant_id == tenant_id, Customer.phone == phone_candidate)
        )

    can_verify_contact = not is_public and payload.metadata.get("identity_verified") is True
    if contact_customer is not None and can_verify_contact:
        if norm_ident is not None:
            try:
                with session.begin_nested():
                    session.add(
                        CustomerIdentity(
                            tenant_id=tenant_id,
                            customer_id=contact_customer.id,
                            channel=payload.channel,
                            external_identifier=norm_ident,
                            verified=True,
                        )
                    )
                    session.flush()
            except IntegrityError:
                pass
        return (
            contact_customer,
            MatchConfidence.VERIFIED_CONTACT_MATCH,
            True,
            warnings,
        )

    if contact_customer is not None and not can_verify_contact:
        warnings.append("unverified_contact_claim")

    # 4. Create a new Customer (+ optional verified/unverified CustomerIdentity).
    # Unverified contact claims do NOT claim verified Customer.email/phone to avoid polluting
    # future verified contact lookups.
    verified_flag = (
        not is_public
        and payload.metadata.get("identity_verified") is True
        and bool(email_candidate or phone_candidate or norm_ident)
    )
    customer = Customer(
        tenant_id=tenant_id,
        display_name=payload.sender_name.strip(),
        email=email_candidate if verified_flag else None,
        phone=phone_candidate if verified_flag else None,
    )
    session.add(customer)
    session.flush()

    if norm_ident is not None:
        try:
            with session.begin_nested():
                session.add(
                    CustomerIdentity(
                        tenant_id=tenant_id,
                        customer_id=customer.id,
                        channel=payload.channel,
                        external_identifier=norm_ident,
                        verified=verified_flag and not is_public,
                    )
                )
                session.flush()
        except IntegrityError:
            # Concurrent worker created the same (tenant_id, channel, external_identifier) first
            raced_ident = session.scalar(
                select(CustomerIdentity)
                .options(joinedload(CustomerIdentity.customer))
                .where(
                    CustomerIdentity.tenant_id == tenant_id,
                    CustomerIdentity.channel == payload.channel,
                    CustomerIdentity.external_identifier == norm_ident,
                )
            )
            if raced_ident is not None:
                session.delete(customer)
                session.flush()
                raced_verified = bool(raced_ident.verified) and not is_public
                conf = (
                    MatchConfidence.CONFIRMED
                    if raced_verified
                    else MatchConfidence.UNVERIFIED_HANDLE
                )
                return (
                    raced_ident.customer,
                    conf,
                    raced_verified,
                    warnings,
                )

    confidence = (
        MatchConfidence.CONFIRMED
        if verified_flag
        else (
            MatchConfidence.UNVERIFIED_HANDLE
            if norm_ident is not None
            else MatchConfidence.NEW_UNVERIFIED
        )
    )
    if not verified_flag:
        warnings.append("unverified_sender_identity")
    return customer, confidence, verified_flag, warnings


def _issues_are_compatible(
    existing_case: Case,
    *,
    incoming_category: CaseCategory,
    incoming_product: str | None,
) -> bool:
    """Check whether a follow-up without an order ID matches an existing case's issue."""
    if (
        existing_case.product_name
        and incoming_product
        and existing_case.product_name.lower() != incoming_product.lower()
    ):
        return False
    if existing_case.category == incoming_category:
        return True
    if (
        existing_case.category in _FULFILLMENT_CATEGORIES
        and incoming_category in _FULFILLMENT_CATEGORIES
    ):
        return True
    if (
        existing_case.category in _HARDWARE_CATEGORIES
        and incoming_category in _HARDWARE_CATEGORIES
        and (
            not existing_case.product_name
            or not incoming_product
            or existing_case.product_name.lower() == incoming_product.lower()
        )
    ):
        return True
    if incoming_category == CaseCategory.GENERAL and (
        not existing_case.product_name
        or not incoming_product
        or existing_case.product_name.lower() == incoming_product.lower()
    ):
        return True
    return False


def _find_matching_case(
    session: Session,
    *,
    tenant_id: UUID,
    customer_id: UUID,
    order_reference: str | None,
    incoming_category: CaseCategory,
    incoming_product: str | None,
    include_closed: bool = False,
) -> Case | None:
    """Find a matching case for the SAME customer (never merges across customers or text alone)."""
    stmt = (
        select(Case)
        .options(joinedload(Case.case_messages).joinedload(CaseMessage.message))
        .where(Case.tenant_id == tenant_id, Case.customer_id == customer_id)
        .order_by(Case.last_received_at.desc(), Case.created_at.desc())
    )
    if include_closed:
        stmt = stmt.where(Case.status == CaseStatus.CLOSED)
    else:
        stmt = stmt.where(Case.status != CaseStatus.CLOSED)

    candidates = list(session.scalars(stmt).unique().all())
    if not candidates:
        return None

    if order_reference is not None:
        for cand in candidates:
            if cand.order_reference and cand.order_reference.strip() == order_reference:
                return cand
        for cand in candidates:
            if not cand.order_reference and _issues_are_compatible(
                cand,
                incoming_category=incoming_category,
                incoming_product=incoming_product,
            ):
                return cand
        return None

    # No order_reference supplied: require compatible issue/product for this same customer
    for cand in candidates:
        if _issues_are_compatible(
            cand,
            incoming_category=incoming_category,
            incoming_product=incoming_product,
        ):
            return cand
    return None


def _load_idempotent_replay(
    session: Session,
    *,
    tenant_id: UUID,
    channel: Channel,
    external_message_id: str,
) -> IngestionResult | None:
    """Load an existing persisted message/case/assessment for idempotent webhook replays."""
    existing_msg = session.scalar(
        select(ComplaintMessage)
        .options(joinedload(ComplaintMessage.case_links))
        .where(
            ComplaintMessage.tenant_id == tenant_id,
            ComplaintMessage.channel == channel,
            ComplaintMessage.external_message_id == external_message_id,
        )
    )
    if existing_msg is None or not existing_msg.case_links:
        return None
    linked_link = existing_msg.case_links[0]
    linked_case = session.scalar(
        select(Case)
        .options(joinedload(Case.customer).joinedload(Customer.identities))
        .where(Case.id == linked_link.case_id, Case.tenant_id == tenant_id)
    )
    latest_assessment = session.scalar(
        select(RiskAssessment)
        .where(RiskAssessment.case_id == linked_link.case_id)
        .order_by(RiskAssessment.assessed_at.desc())
        .limit(1)
    )
    if linked_case is None or latest_assessment is None:
        return None

    meta = existing_msg.metadata_ if isinstance(existing_msg.metadata_, dict) else {}
    if isinstance(meta.get("identity_verified"), bool):
        is_verified = bool(meta["identity_verified"])
    else:
        is_verified = bool(
            linked_case.customer
            and any(ident.verified for ident in linked_case.customer.identities)
        )
    raw_conf = meta.get("match_confidence")
    try:
        confidence = (
            MatchConfidence(raw_conf)
            if isinstance(raw_conf, str)
            else (
                MatchConfidence.CONFIRMED if is_verified else MatchConfidence.UNVERIFIED_HANDLE
            )
        )
    except ValueError:
        confidence = (
            MatchConfidence.CONFIRMED if is_verified else MatchConfidence.UNVERIFIED_HANDLE
        )

    return IngestionResult(
        message=existing_msg,
        case=linked_case,
        assessment=latest_assessment,
        relationship_type=linked_link.relationship_type,
        match_confidence=confidence,
        identity_verified=is_verified,
        idempotent_replay=True,
        duplicate_of_message_id=existing_msg.id,
        warnings=["idempotent_event_replay"],
    )


def ingest_complaint_message(
    session: Session,
    *,
    tenant_id: UUID,
    payload: ComplaintMessageCreate,
) -> IngestionResult:
    """Ingest a complaint message idempotently, resolve customer identity, and link/create case."""
    order_reference = _extract_order_reference(payload)
    product_name = _extract_product_name(payload.raw_text)
    fingerprint = _compute_fingerprint(payload, order_reference)

    # 1. Strict idempotent event replay on (tenant_id, channel, external_message_id)
    if payload.external_message_id:
        replay = _load_idempotent_replay(
            session,
            tenant_id=tenant_id,
            channel=payload.channel,
            external_message_id=payload.external_message_id,
        )
        if replay is not None:
            return replay

    # 2. Resolve customer identity (unverified social handles never become verified)
    customer, match_confidence, identity_verified, warnings = _resolve_customer_identity(
        session,
        tenant_id=tenant_id,
        payload=payload,
    )

    # Guard against merging another customer's order via an unverified order_reference claim
    if order_reference is not None and not identity_verified:
        foreign_order_case = session.scalar(
            select(Case).where(
                Case.tenant_id == tenant_id,
                Case.order_reference == order_reference,
                Case.customer_id != customer.id,
            )
        )
        if foreign_order_case is not None:
            warnings.append(
                f"unverified_order_reference_collision:{foreign_order_case.case_reference}"
            )

    # 3. Persist the inbound ComplaintMessage verbatim
    msg_metadata = dict(payload.metadata)
    msg_metadata.setdefault("ingestion_fingerprint", fingerprint)
    if order_reference is not None:
        msg_metadata.setdefault("order_reference", order_reference)
    if "unverified_contact_claim" in warnings:
        if isinstance(payload.metadata.get("customer_email"), str):
            msg_metadata.setdefault(
                "unverified_claimed_email", payload.metadata["customer_email"].strip().lower()
            )
        if isinstance(payload.metadata.get("customer_phone"), str):
            msg_metadata.setdefault(
                "unverified_claimed_phone", payload.metadata["customer_phone"].strip()
            )
    msg_metadata["match_confidence"] = match_confidence.value
    msg_metadata["identity_verified"] = identity_verified

    preliminary = classify_complaint([type("_TmpMsg", (), {
        "raw_text": payload.raw_text,
        "attachments": payload.attachments,
        "channel": payload.channel,
        "received_at": payload.received_at,
        "metadata_": msg_metadata,
        "id": None,
    })()])

    # 4. Find matching ACTIVE case for this same customer (never across different customers)
    matched_case = _find_matching_case(
        session,
        tenant_id=tenant_id,
        customer_id=customer.id,
        order_reference=order_reference,
        incoming_category=preliminary.category,
        incoming_product=product_name,
        include_closed=False,
    )

    prior_closed_ref: str | None = None
    if matched_case is None:
        closed_match = _find_matching_case(
            session,
            tenant_id=tenant_id,
            customer_id=customer.id,
            order_reference=order_reference,
            incoming_category=preliminary.category,
            incoming_product=product_name,
            include_closed=True,
        )
        if closed_match is not None:
            prior_closed_ref = closed_match.case_reference
            msg_metadata["prior_closed_case_reference"] = prior_closed_ref
            warnings.append(f"follow_up_after_closed_case:{prior_closed_ref}")

    message = ComplaintMessage(
        tenant_id=tenant_id,
        channel=payload.channel,
        external_message_id=payload.external_message_id,
        customer_id=customer.id,
        sender_name=payload.sender_name.strip(),
        sender_identifier=payload.sender_identifier.strip() if payload.sender_identifier else None,
        raw_text=payload.raw_text,
        language=payload.language,
        received_at=payload.received_at,
        metadata_=msg_metadata,
        attachments=list(payload.attachments),
    )
    try:
        with session.begin_nested():
            session.add(message)
            session.flush()
    except IntegrityError:
        if payload.external_message_id:
            session.rollback()
            replay = _load_idempotent_replay(
                session,
                tenant_id=tenant_id,
                channel=payload.channel,
                external_message_id=payload.external_message_id,
            )
            if replay is not None:
                return replay
        raise

    duplicate_of_id: UUID | None = None
    if matched_case is not None:
        if session.bind is not None and session.bind.dialect.name != "sqlite":
            session.scalar(
                select(Case.id)
                .where(Case.id == matched_case.id, Case.tenant_id == tenant_id)
                .with_for_update()
            )
            session.expire(matched_case, ["case_messages", "first_received_at", "last_received_at"])
        existing_links = list(
            session.scalars(
                select(CaseMessage)
                .options(joinedload(CaseMessage.message))
                .where(CaseMessage.case_id == matched_case.id)
            ).all()
        )
        norm_incoming = _normalize_text(payload.raw_text)
        existing_channels = {link.message.channel for link in existing_links}
        dup_msg = next(
            (
                link.message
                for link in existing_links
                if _normalize_text(link.message.raw_text) == norm_incoming
            ),
            None,
        )
        if dup_msg is not None:
            relationship = RelationshipType.DUPLICATE
            duplicate_of_id = dup_msg.id
            warnings.append("duplicate_message_linked_to_existing_case")
        elif payload.channel not in existing_channels:
            relationship = RelationshipType.CROSS_CHANNEL
        else:
            relationship = RelationshipType.FOLLOW_UP

        if as_utc(payload.received_at) < as_utc(matched_case.first_received_at):
            matched_case.first_received_at = payload.received_at
        if as_utc(payload.received_at) > as_utc(matched_case.last_received_at):
            matched_case.last_received_at = payload.received_at
        if order_reference and not matched_case.order_reference:
            matched_case.order_reference = order_reference
        if product_name and not matched_case.product_name:
            matched_case.product_name = product_name

        session.add(
            CaseMessage(
                case_id=matched_case.id,
                message_id=message.id,
                linked_at=payload.received_at,
                relationship_type=relationship,
            )
        )
        session.flush()
        session.expire(matched_case, ["case_messages"])
        target_case = matched_case
        audit_action = "CASE_LINKED"
    else:
        relationship = RelationshipType.PRIMARY
        title_text = payload.raw_text.strip().splitlines()[0][:120]
        description = payload.raw_text.strip()
        if prior_closed_ref:
            description = f"[Follow-up after closed {prior_closed_ref}] {description}"

        target_case: Case | None = None
        for _attempt in range(5):
            case_ref = _next_case_reference(session, tenant_id)
            candidate_case = Case(
                tenant_id=tenant_id,
                case_reference=case_ref,
                customer_id=customer.id,
                title=title_text or f"Complaint {case_ref}",
                description=description,
                category=preliminary.category,
                status=CaseStatus.NEW,
                priority=Priority.UNCLASSIFIED,
                product_name=product_name,
                order_reference=order_reference,
                latest_customer_request=payload.raw_text.strip(),
                first_received_at=payload.received_at,
                last_received_at=payload.received_at,
            )
            try:
                with session.begin_nested():
                    session.add(candidate_case)
                    session.flush()
                target_case = candidate_case
                break
            except IntegrityError:
                continue
        if target_case is None:
            raise RuntimeError(
                "Failed to allocate a unique case_reference after concurrent retries."
            )
        session.add(
            CaseMessage(
                case_id=target_case.id,
                message_id=message.id,
                linked_at=payload.received_at,
                relationship_type=relationship,
            )
        )
        session.flush()
        audit_action = "CASE_CREATED_AFTER_CLOSED" if prior_closed_ref else "CASE_CREATED"

    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=target_case.id,
        actor_type=ActorType.SYSTEM,
        actor_id="ingestion.service",
        action=audit_action,
        target_type="case",
        target_id=target_case.case_reference,
        details={
            "message_id": str(message.id),
            "channel": payload.channel.value,
            "relationship_type": relationship.value,
            "match_confidence": match_confidence.value,
            "identity_verified": identity_verified,
            "order_reference": order_reference,
            "duplicate_of_message_id": str(duplicate_of_id) if duplicate_of_id else None,
            "prior_closed_case_reference": prior_closed_ref,
        },
    )

    assessment = assess_case(
        session,
        target_case.id,
        supersede_stale_approvals=False,
        auto_commit=False,
    )

    # Check if customer follow-up changed or withdrew an active cancellation/refund intent
    session.expire(target_case, ["case_messages"])
    ordered_msgs = [
        link.message
        for link in sorted(
            session.scalars(
                select(CaseMessage)
                .options(joinedload(CaseMessage.message))
                .where(CaseMessage.case_id == target_case.id)
            ).all(),
            key=lambda link: (as_utc(link.message.received_at), as_utc(link.linked_at)),
        )
    ]
    post_class = classify_complaint(ordered_msgs)
    superseded_ids = supersede_stale_pending_approvals(
        session,
        case=target_case,
        classification_category=post_class.category,
        intent_withdrawn=post_class.intent_withdrawn,
        conflicting_intent=post_class.conflicting_intent,
        actor_id="ingestion.intent_guard",
    )
    if matched_case is not None and relationship != RelationshipType.DUPLICATE:
        from queuemind.responses.service import supersede_stale_response_drafts

        draft_reason = (
            "Customer withdrew or changed intent on follow-up message."
            if (post_class.intent_withdrawn or post_class.conflicting_intent or superseded_ids)
            else "New customer message received after response draft was created."
        )
        supersede_stale_response_drafts(
            session,
            case=target_case,
            reason=draft_reason,
            actor_id="ingestion.intent_guard",
        )
    session.commit()
    session.refresh(target_case)
    session.refresh(assessment)
    session.refresh(message)

    return IngestionResult(
        message=message,
        case=target_case,
        assessment=assessment,
        relationship_type=relationship,
        match_confidence=match_confidence,
        identity_verified=identity_verified,
        idempotent_replay=False,
        duplicate_of_message_id=duplicate_of_id,
        prior_closed_case_reference=prior_closed_ref,
        superseded_approval_ids=superseded_ids,
        warnings=warnings,
    )
