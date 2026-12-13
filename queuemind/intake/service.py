"""Durable multi-channel intake coordinator with crash recovery and idempotency."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from queuemind.audit import record_audit_event
from queuemind.db.base import utc_now
from queuemind.db.models import Case, ComplaintMessage, InboundWebhookEvent
from queuemind.enums import ActorType, Channel, InboundEventStatus, Priority, RelationshipType
from queuemind.ingestion import IngestionResult, ingest_complaint_message
from queuemind.intake.contracts import NormalizedInboundMessage
from queuemind.observability import get_logger, sanitize_log_text

logger = get_logger("queuemind.intake")


@dataclass
class IntakeAcceptanceItem:
    """Sanitized outcome for a single normalized inbound message."""

    channel: Channel
    external_event_id: str
    external_message_id: str
    conversation_id: str | None
    case_reference: str
    case_id: UUID
    message_id: UUID
    priority: Priority
    relationship_type: RelationshipType
    identity_verified: bool
    idempotent_replay: bool
    warnings: list[str]


def _replay_from_existing_inbox(
    session: Session,
    *,
    existing_event: InboundWebhookEvent,
    normalized: NormalizedInboundMessage,
) -> IngestionResult | None:
    if existing_event.complaint_message_id is None or existing_event.case_id is None:
        return None
    if existing_event.status not in {InboundEventStatus.PROCESSED, InboundEventStatus.DUPLICATE}:
        return None
    return ingest_complaint_message(
        session,
        tenant_id=normalized.identity_context.tenant_id,
        payload=normalized.to_complaint_create(
            expected_tenant_id=normalized.identity_context.tenant_id
        ),
    )


def _persist_received_receipt(
    session: Session,
    *,
    item: NormalizedInboundMessage,
    signature_verified: bool,
) -> InboundWebhookEvent:
    """Durably commit or lock/reopen an InboundWebhookEvent in RECEIVED state before ingestion."""
    tenant_id = item.identity_context.tenant_id
    existing = session.scalar(
        select(InboundWebhookEvent).where(
            InboundWebhookEvent.tenant_id == tenant_id,
            InboundWebhookEvent.channel == item.channel,
            InboundWebhookEvent.external_event_id == item.external_event_id,
        )
    )
    if existing is not None:
        if existing.status == InboundEventStatus.FAILED:
            existing.status = InboundEventStatus.RECEIVED
            existing.error_code = None
            existing.http_status = None
            session.commit()
            session.refresh(existing)
        return existing

    candidate = InboundWebhookEvent(
        tenant_id=tenant_id,
        channel=item.channel,
        provider_name=item.provider_name,
        external_event_id=item.external_event_id,
        conversation_id=item.conversation_id,
        status=InboundEventStatus.RECEIVED,
        signature_verified=signature_verified,
        received_at=item.received_at,
    )
    try:
        session.add(candidate)
        session.commit()
        session.refresh(candidate)
        return candidate
    except IntegrityError:
        session.rollback()
        existing_after_race = session.scalar(
            select(InboundWebhookEvent).where(
                InboundWebhookEvent.tenant_id == tenant_id,
                InboundWebhookEvent.channel == item.channel,
                InboundWebhookEvent.external_event_id == item.external_event_id,
            )
        )
        if existing_after_race is None:
            raise
        return existing_after_race


def _mark_inbox_failed(session: Session, inbox_id: UUID, exc: Exception) -> None:
    """Safely record FAILED inbox status after rolling back a broken transaction."""
    try:
        session.rollback()
        stored_inbox = session.get(InboundWebhookEvent, inbox_id)
        if stored_inbox is not None and stored_inbox.status not in {
            InboundEventStatus.PROCESSED,
            InboundEventStatus.DUPLICATE,
        }:
            stored_inbox.status = InboundEventStatus.FAILED
            stored_inbox.http_status = 503
            stored_inbox.error_code = type(exc).__name__[:120]
            stored_inbox.processed_at = utc_now()
            session.commit()
    except SQLAlchemyError:
        try:
            session.rollback()
        except SQLAlchemyError:
            pass


def reconcile_stuck_received_events(
    session: Session,
    *,
    tenant_id: UUID | None = None,
) -> list[UUID]:
    """Recover stuck RECEIVED events where ComplaintMessage already committed before receipt update.

    Events with no matching ComplaintMessage are marked FAILED for monitoring/retry alerts.
    """
    stmt = select(InboundWebhookEvent).where(
        InboundWebhookEvent.status == InboundEventStatus.RECEIVED
    )
    if tenant_id is not None:
        stmt = stmt.where(InboundWebhookEvent.tenant_id == tenant_id)
    stuck_rows = list(session.scalars(stmt).all())
    recovered_ids: list[UUID] = []

    for row in stuck_rows:
        msg = session.scalar(
            select(ComplaintMessage).where(
                ComplaintMessage.tenant_id == row.tenant_id,
                ComplaintMessage.channel == row.channel,
                ComplaintMessage.external_message_id == row.external_event_id,
            )
        )
        if msg is not None and msg.case_links:
            case_id = msg.case_links[0].case_id
            row.status = InboundEventStatus.PROCESSED
            row.http_status = 200
            row.complaint_message_id = msg.id
            row.case_id = case_id
            row.error_code = None
            row.processed_at = utc_now()
            record_audit_event(
                session,
                tenant_id=row.tenant_id,
                case_id=case_id,
                actor_type=ActorType.SYSTEM,
                actor_id="intake.reconciliation",
                action="INTAKE_EVENT_RECOVERED",
                target_type="inbound_webhook_event",
                target_id=str(row.id),
                details={
                    "channel": row.channel.value,
                    "external_event_id": row.external_event_id,
                    "recovered_status": "PROCESSED",
                },
            )
            recovered_ids.append(row.id)
        else:
            row.status = InboundEventStatus.FAILED
            row.http_status = 503
            row.error_code = "CrashBeforeIngestionRecovery"
            row.processed_at = utc_now()
            recovered_ids.append(row.id)

    if recovered_ids:
        session.commit()
    return recovered_ids


def process_normalized_messages(
    session: Session,
    *,
    messages: list[NormalizedInboundMessage],
    signature_verified: bool,
) -> list[IntakeAcceptanceItem]:
    """Durably track each normalized message in the inbox ledger and ingest it atomically."""
    outcomes: list[IntakeAcceptanceItem] = []

    for item in messages:
        tenant_id = item.identity_context.tenant_id
        complaint_payload = item.to_complaint_create(expected_tenant_id=tenant_id)

        existing_inbox = session.scalar(
            select(InboundWebhookEvent).where(
                InboundWebhookEvent.tenant_id == tenant_id,
                InboundWebhookEvent.channel == item.channel,
                InboundWebhookEvent.external_event_id == item.external_event_id,
            )
        )

        if existing_inbox is not None:
            replay = _replay_from_existing_inbox(
                session, existing_event=existing_inbox, normalized=item
            )
            if replay is not None:
                logger.info(
                    "intake_idempotent_replay",
                    extra={
                        "channel": item.channel.value,
                        "provider": item.provider_name,
                        "external_event_id": item.external_event_id,
                        "case_reference": replay.case.case_reference,
                    },
                )
                outcomes.append(
                    IntakeAcceptanceItem(
                        channel=item.channel,
                        external_event_id=item.external_event_id,
                        external_message_id=item.external_message_id,
                        conversation_id=item.conversation_id,
                        case_reference=replay.case.case_reference,
                        case_id=replay.case.id,
                        message_id=replay.message.id,
                        priority=replay.assessment.priority,
                        relationship_type=replay.relationship_type,
                        identity_verified=replay.identity_verified,
                        idempotent_replay=True,
                        warnings=list(replay.warnings),
                    )
                )
                continue

        inbox_row = _persist_received_receipt(
            session,
            item=item,
            signature_verified=signature_verified,
        )

        # If a concurrent worker already finished processing this exact receipt, replay cleanly
        if inbox_row.status in {InboundEventStatus.PROCESSED, InboundEventStatus.DUPLICATE}:
            replay = _replay_from_existing_inbox(
                session, existing_event=inbox_row, normalized=item
            )
            if replay is not None:
                outcomes.append(
                    IntakeAcceptanceItem(
                        channel=item.channel,
                        external_event_id=item.external_event_id,
                        external_message_id=item.external_message_id,
                        conversation_id=item.conversation_id,
                        case_reference=replay.case.case_reference,
                        case_id=replay.case.id,
                        message_id=replay.message.id,
                        priority=replay.assessment.priority,
                        relationship_type=replay.relationship_type,
                        identity_verified=replay.identity_verified,
                        idempotent_replay=True,
                        warnings=list(replay.warnings),
                    )
                )
                continue

        try:
            ingested = ingest_complaint_message(
                session,
                tenant_id=tenant_id,
                payload=complaint_payload,
            )
        except Exception as exc:
            _mark_inbox_failed(session, inbox_row.id, exc)
            logger.error(
                "intake_ingestion_failed",
                extra={
                    "channel": item.channel.value,
                    "provider": item.provider_name,
                    "external_event_id": item.external_event_id,
                    "error_type": type(exc).__name__,
                    "detail": sanitize_log_text(str(exc)),
                },
            )
            raise

        stored_inbox = session.get(InboundWebhookEvent, inbox_row.id)
        if stored_inbox is not None and stored_inbox.status in {
            InboundEventStatus.RECEIVED,
            InboundEventStatus.FAILED,
        }:
            stored_inbox.status = (
                InboundEventStatus.DUPLICATE
                if ingested.idempotent_replay
                else InboundEventStatus.PROCESSED
            )
            stored_inbox.http_status = 200
            stored_inbox.complaint_message_id = ingested.message.id
            stored_inbox.case_id = ingested.case.id
            stored_inbox.error_code = None
            stored_inbox.processed_at = utc_now()
            session.commit()

        refreshed_case = session.get(Case, ingested.case.id) or ingested.case
        logger.info(
            "intake_processed",
            extra={
                "channel": item.channel.value,
                "provider": item.provider_name,
                "external_event_id": item.external_event_id,
                "case_reference": refreshed_case.case_reference,
                "priority": ingested.assessment.priority.value,
                "identity_verified": ingested.identity_verified,
                "idempotent_replay": ingested.idempotent_replay,
            },
        )
        outcomes.append(
            IntakeAcceptanceItem(
                channel=item.channel,
                external_event_id=item.external_event_id,
                external_message_id=item.external_message_id,
                conversation_id=item.conversation_id,
                case_reference=refreshed_case.case_reference,
                case_id=refreshed_case.id,
                message_id=ingested.message.id,
                priority=ingested.assessment.priority,
                relationship_type=ingested.relationship_type,
                identity_verified=ingested.identity_verified,
                idempotent_replay=ingested.idempotent_replay,
                warnings=list(ingested.warnings),
            )
        )

    return outcomes
