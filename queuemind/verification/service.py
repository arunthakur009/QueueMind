"""Deterministic read-only verification helpers comparing customer claims against stored records."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.db.models import Case, ComplaintMessage, ExternalActionExecution
from queuemind.enums import (
    ExternalActionStatus,
    VerificationStatus,
    VerificationType,
)
from queuemind.schemas.api import VerificationFindingResponse


def _ordered_messages(case: Case) -> list[ComplaintMessage]:
    links = sorted(
        case.case_messages,
        key=lambda link: (link.message.received_at, link.message.id),
    )
    return [link.message for link in links]


def _merged_text(messages: list[ComplaintMessage]) -> str:
    return " ".join(msg.raw_text.lower() for msg in messages if msg.raw_text)


def _latest_customer_claim(case: Case, messages: list[ComplaintMessage]) -> str | None:
    if messages:
        return messages[-1].raw_text
    return case.latest_customer_request


def _has_verified_identity(case: Case) -> bool:
    if case.customer is None:
        return False
    return any(identity.verified for identity in case.customer.identities)


def _base_missing_info(case: Case, *, include_order: bool = True) -> list[str]:
    missing: list[str] = []
    if include_order and not case.order_reference:
        missing.append("order_reference")
    if case.customer is None or not _has_verified_identity(case):
        missing.append("verified_customer_identity")
    return missing


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _extract_metadata_record(
    messages: list[ComplaintMessage],
    *keys: str,
) -> tuple[Any | None, datetime | None]:
    found: Any | None = None
    found_ts: datetime | None = None
    for msg in messages:
        meta = msg.metadata_ if isinstance(msg.metadata_, dict) else {}
        for key in keys:
            value = meta.get(key)
            if value is not None:
                found = value
                found_ts = msg.received_at
    return found, found_ts


def _parse_optional_timestamp(value: Any, fallback: datetime | None) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return fallback
    return fallback


def _case_executions_for_adapters(
    session: Session,
    *,
    tenant_id: UUID,
    case_id: UUID,
    adapters: tuple[str, ...],
) -> list[ExternalActionExecution]:
    return list(
        session.scalars(
            select(ExternalActionExecution)
            .where(
                ExternalActionExecution.tenant_id == tenant_id,
                ExternalActionExecution.case_id == case_id,
                ExternalActionExecution.adapter_name.in_(adapters),
            )
            .order_by(ExternalActionExecution.created_at.desc())
        ).all()
    )


def verify_order_record(session: Session, case: Case) -> VerificationFindingResponse:
    """Verify order and delivery details using stored case, mock OMS metadata, and executions."""
    messages = _ordered_messages(case)
    text = _merged_text(messages)
    claim = _latest_customer_claim(case, messages)
    missing = _base_missing_info(case, include_order=True)

    raw_order, msg_ts = _extract_metadata_record(
        messages, "mock_order_record", "order_record"
    )
    if raw_order is None:
        raw_company, comp_ts = _extract_metadata_record(messages, "mock_company_record")
        if isinstance(raw_company, dict) and any(
            k in raw_company for k in ("delivery_status", "order_status", "tracking_status")
        ):
            raw_order = raw_company
            msg_ts = comp_ts

    oms_executions = _case_executions_for_adapters(
        session,
        tenant_id=case.tenant_id,
        case_id=case.id,
        adapters=("order_management",),
    )

    claims_not_delivered = any(
        phrase in text
        for phrase in (
            "not delivered",
            "never delivered",
            "not received",
            "still waiting",
            "hasn't arrived",
            "has not arrived",
        )
    )
    claims_delivered = "delivered" in text and not claims_not_delivered
    claims_cancelled = "cancel" in text

    if isinstance(raw_order, dict):
        order_ref = str(raw_order.get("order_reference") or case.order_reference or "unspecified")
        delivery_status = str(
            raw_order.get("delivery_status")
            or raw_order.get("order_status")
            or raw_order.get("status")
            or ""
        ).lower()
        rec_ts = _parse_optional_timestamp(
            raw_order.get("delivered_at") or raw_order.get("updated_at"),
            msg_ts,
        )
        source = str(raw_order.get("verification_source") or "mock_oms_record")
        is_delivered = delivery_status in {"delivered", "completed"}
        contradiction = (claims_not_delivered and is_delivered) or (
            claims_delivered and bool(delivery_status) and not is_delivered
        )
        status = (
            VerificationStatus.CONTRADICTED
            if contradiction
            else (
                VerificationStatus.VERIFIED
                if delivery_status
                in {
                    "delivered",
                    "completed",
                    "in_transit",
                    "shipped",
                    "dispatched",
                    "processing",
                    "cancelled",
                    "canceled",
                    "confirmed",
                }
                else VerificationStatus.UNVERIFIED
            )
        )
        summary = (
            f"Mock order record for order #{order_ref} reports status "
            f"'{delivery_status or 'unknown'}', "
            f"contradicting the customer's reported delivery status."
            if contradiction
            else (
                f"Mock order record for order #{order_ref} reports status "
                f"'{delivery_status or 'unknown'}'."
            )
        )
        return VerificationFindingResponse(
            status=status,
            verification_type=VerificationType.ORDER,
            case_reference=case.case_reference,
            evidence_summary=summary,
            evidence_source=source,
            evidence_timestamp=rec_ts,
            is_mock_source=True,
            source_mode="mock_adapter",
            customer_claim_summary=claim,
            company_record_summary=dict(raw_order),
            limitations=[
                "Company order record comes from non-live mock data; live OMS/carrier APIs "
                "are not connected."
            ],
            missing_information=_dedupe(
                [item for item in missing if item != "order_reference"]
                if order_ref != "unspecified"
                else missing
            ),
        )

    succeeded_exec = next(
        (ex for ex in oms_executions if ex.status == ExternalActionStatus.EXECUTION_SUCCEEDED),
        None,
    )
    if succeeded_exec is not None:
        ext_ref = succeeded_exec.response_payload.get("external_reference") or str(
            succeeded_exec.id
        )
        real_effect = bool(succeeded_exec.response_payload.get("real_side_effect", False))
        return VerificationFindingResponse(
            status=(
                VerificationStatus.VERIFIED
                if claims_cancelled
                else VerificationStatus.UNVERIFIED
            ),
            verification_type=VerificationType.ORDER,
            case_reference=case.case_reference,
            evidence_summary=(
                f"Mock OrderManagementAdapter recorded {succeeded_exec.status.value} "
                f"(ref={ext_ref})."
            ),
            evidence_source=succeeded_exec.adapter_name,
            evidence_timestamp=succeeded_exec.completed_at or succeeded_exec.created_at,
            is_mock_source=True,
            source_mode="mock_adapter",
            customer_claim_summary=claim,
            company_record_summary={
                "external_reference": ext_ref,
                "status": succeeded_exec.status.value,
                "real_side_effect": real_effect,
                "payload": succeeded_exec.response_payload,
            },
            limitations=[
                "Mock order adapter execution only (real_side_effect=false); "
                "no live OMS cancellation or shipment lookup occurred."
            ],
            missing_information=_dedupe([*missing, "shipping_tracking_status"]),
        )

    if case.order_reference:
        return VerificationFindingResponse(
            status=VerificationStatus.UNAVAILABLE,
            verification_type=VerificationType.ORDER,
            case_reference=case.case_reference,
            evidence_summary=(
                f"Case records order_reference='{case.order_reference}', "
                "but no company OMS order or carrier tracking record is available."
            ),
            evidence_source="case_database",
            evidence_timestamp=case.last_received_at,
            is_mock_source=False,
            source_mode="unavailable",
            customer_claim_summary=claim,
            company_record_summary={"order_reference": case.order_reference},
            limitations=[
                "No live OMS or shipping carrier integration is connected to verify "
                "delivery status."
            ],
            missing_information=_dedupe([*missing, "shipping_tracking_status", "oms_order_record"]),
        )

    return VerificationFindingResponse(
        status=VerificationStatus.UNAVAILABLE,
        verification_type=VerificationType.ORDER,
        case_reference=case.case_reference,
        evidence_summary="No order reference or company order record is available for this case.",
        evidence_source="none",
        evidence_timestamp=None,
        is_mock_source=False,
        source_mode="unavailable",
        customer_claim_summary=claim,
        company_record_summary=None,
        limitations=[
            "Order reference was not provided and no live OMS integration is connected."
        ],
        missing_information=_dedupe([*missing, "oms_order_record"]),
    )


def verify_refund_status(session: Session, case: Case) -> VerificationFindingResponse:
    """Verify refund records while strictly forbidding unsupported bank-receipt claims."""
    messages = _ordered_messages(case)
    text = _merged_text(messages)
    claim = _latest_customer_claim(case, messages)
    missing = _base_missing_info(case, include_order=True)

    raw_refund, msg_ts = _extract_metadata_record(
        messages, "mock_refund_record", "mock_company_record"
    )
    executions = _case_executions_for_adapters(
        session,
        tenant_id=case.tenant_id,
        case_id=case.id,
        adapters=("payment_refund",),
    )

    claims_already_refunded = any(
        phrase in text for phrase in ("already refunded", "refund received", "got the refund")
    )

    succeeded_exec = next(
        (ex for ex in executions if ex.status == ExternalActionStatus.EXECUTION_SUCCEEDED),
        None,
    )
    if succeeded_exec is not None:
        ext_ref = succeeded_exec.response_payload.get("external_reference") or str(
            succeeded_exec.id
        )
        real_effect = bool(succeeded_exec.response_payload.get("real_side_effect", False))
        return VerificationFindingResponse(
            status=VerificationStatus.VERIFIED,
            verification_type=VerificationType.REFUND,
            case_reference=case.case_reference,
            evidence_summary=(
                f"Mock payment adapter recorded {succeeded_exec.status.value} "
                f"(ref={ext_ref}). Internal mock processing only; "
                "cannot confirm bank account receipt."
            ),
            evidence_source=succeeded_exec.adapter_name,
            evidence_timestamp=succeeded_exec.completed_at or succeeded_exec.created_at,
            is_mock_source=True,
            source_mode="mock_adapter",
            customer_claim_summary=claim,
            company_record_summary={
                "external_reference": ext_ref,
                "status": succeeded_exec.status.value,
                "real_side_effect": real_effect,
                "payload": succeeded_exec.response_payload,
            },
            limitations=[
                "Mock payment adapter only (real_side_effect=false); no real funds "
                "were transferred.",
                "Internal processing record cannot confirm that the refund reached "
                "the customer's bank account.",
            ],
            missing_information=_dedupe([*missing, "live_payment_gateway_verification"]),
        )

    if isinstance(raw_refund, dict) and any(
        k in raw_refund for k in ("refund_status", "status", "refund_reference", "transaction_id")
    ):
        refund_status = str(
            raw_refund.get("refund_status") or raw_refund.get("status") or ""
        ).lower()
        month_year_specified = raw_refund.get("month_year_specified", True)
        independently_verified = bool(raw_refund.get("independently_verified", False))
        has_reference = bool(
            case.order_reference
            or raw_refund.get("order_reference")
            or raw_refund.get("refund_reference")
            or raw_refund.get("transaction_id")
        )
        source = str(raw_refund.get("verification_source") or "source_provided_mock_data")
        rec_ts = _parse_optional_timestamp(
            raw_refund.get("processed_at") or raw_refund.get("updated_at"),
            msg_ts,
        )

        is_negative = refund_status in {
            "rejected",
            "failed",
            "not_initiated",
            "cancelled",
            "denied",
        }
        if claims_already_refunded and is_negative:
            return VerificationFindingResponse(
                status=VerificationStatus.CONTRADICTED,
                verification_type=VerificationType.REFUND,
                case_reference=case.case_reference,
                evidence_summary=(
                    f"Mock company refund record shows status '{refund_status}', contradicting the "
                    "customer's claim that the refund was completed."
                ),
                evidence_source=source,
                evidence_timestamp=rec_ts,
                is_mock_source=True,
                source_mode="mock_adapter",
                customer_claim_summary=claim,
                company_record_summary=dict(raw_refund),
                limitations=[
                    "Record comes from non-live mock data; no live payment gateway "
                    "confirmation available.",
                    "Cannot confirm bank settlement status independently.",
                ],
                missing_information=_dedupe([*missing, "live_payment_gateway_verification"]),
            )

        is_processed = "processed" in refund_status or refund_status in {"settled", "completed"}
        is_ambiguous = (month_year_specified is False) or not has_reference
        if is_processed and not is_ambiguous:
            return VerificationFindingResponse(
                status=VerificationStatus.VERIFIED,
                verification_type=VerificationType.REFUND,
                case_reference=case.case_reference,
                evidence_summary=(
                    f"Mock company refund record shows internal status '{refund_status}' "
                    f"(independently_verified={str(independently_verified).lower()}). "
                    "Internal mock processing cannot confirm bank account receipt."
                ),
                evidence_source=source,
                evidence_timestamp=rec_ts,
                is_mock_source=True,
                source_mode="mock_adapter",
                customer_claim_summary=claim,
                company_record_summary=dict(raw_refund),
                limitations=[
                    "Mock company refund record only; not a live payment gateway integration.",
                    "Internal refund processing does not confirm settlement into the "
                    "customer's bank account.",
                ],
                missing_information=_dedupe(
                    [item for item in missing if item != "order_reference"]
                    if has_reference
                    else [*missing]
                ),
            )

        return VerificationFindingResponse(
            status=VerificationStatus.UNVERIFIED,
            verification_type=VerificationType.REFUND,
            case_reference=case.case_reference,
            evidence_summary=(
                f"Source-provided mock record notes refund_status='{refund_status or 'unknown'}' "
                f"with independently_verified={str(independently_verified).lower()}; missing "
                "unambiguous date/order proof, and cannot confirm bank receipt."
            ),
            evidence_source=source,
            evidence_timestamp=rec_ts,
            is_mock_source=True,
            source_mode="mock_adapter",
            customer_claim_summary=claim,
            company_record_summary=dict(raw_refund),
            limitations=[
                "Source mock record lacks complete month/year or order/transaction proof.",
                "Cannot confirm whether the refund reached the customer's bank account; "
                "live payment gateway verification is unavailable.",
            ],
            missing_information=_dedupe([*missing, "live_payment_gateway_verification"]),
        )

    return VerificationFindingResponse(
        status=VerificationStatus.UNAVAILABLE,
        verification_type=VerificationType.REFUND,
        case_reference=case.case_reference,
        evidence_summary=(
            "No company refund record or mock payment execution exists for this case."
        ),
        evidence_source="none",
        evidence_timestamp=None,
        is_mock_source=False,
        source_mode="unavailable",
        customer_claim_summary=claim,
        company_record_summary=None,
        limitations=[
            "No refund record exists in the database and no live payment gateway is connected."
        ],
        missing_information=_dedupe([*missing, "payment_gateway_refund_record"]),
    )


def verify_installation_history(session: Session, case: Case) -> VerificationFindingResponse:
    """Verify installation visit and official fee records against stored metadata."""
    _ = session
    messages = _ordered_messages(case)
    text = _merged_text(messages)
    claim = _latest_customer_claim(case, messages)
    missing = _base_missing_info(case, include_order=True)

    raw_inst, msg_ts = _extract_metadata_record(
        messages, "mock_installation_record", "installation_record"
    )
    claims_extra_cash = any(
        phrase in text
        for phrase in ("extra cash", "for fitting", "bribe", "extra money", "unofficial")
    )
    claims_not_installed = any(
        phrase in text
        for phrase in ("not installed", "never visited", "no technician", "never installed")
    )

    if isinstance(raw_inst, dict):
        inst_status = str(raw_inst.get("status") or "").lower()
        official_fee = raw_inst.get("official_fee")
        rec_ts = _parse_optional_timestamp(
            raw_inst.get("completed_at") or raw_inst.get("scheduled_at"),
            msg_ts,
        )
        source = str(raw_inst.get("verification_source") or "mock_installation_record")
        fee_contradiction = (
            claims_extra_cash
            and official_fee is not None
            and float(official_fee) == 0.0
        )
        visit_contradiction = claims_not_installed and inst_status in {"completed", "installed"}
        contradiction = fee_contradiction or visit_contradiction

        if contradiction:
            status = VerificationStatus.CONTRADICTED
            summary = (
                "Mock installation record conflicts with the reported visit/fee claim: "
                f"status='{inst_status or 'unknown'}', official_fee={official_fee}."
            )
        elif inst_status in {"completed", "installed", "scheduled", "assigned"}:
            status = VerificationStatus.VERIFIED
            summary = (
                f"Mock installation record shows status='{inst_status}', "
                f"technician_id='{raw_inst.get('technician_id', 'unspecified')}', "
                f"official_fee={official_fee}."
            )
        else:
            status = VerificationStatus.UNVERIFIED
            summary = "Installation record metadata is incomplete."

        return VerificationFindingResponse(
            status=status,
            verification_type=VerificationType.INSTALLATION,
            case_reference=case.case_reference,
            evidence_summary=summary,
            evidence_source=source,
            evidence_timestamp=rec_ts,
            is_mock_source=True,
            source_mode="mock_adapter",
            customer_claim_summary=claim,
            company_record_summary=dict(raw_inst),
            limitations=[
                "Installation data comes from non-live mock records; live field-service "
                "dispatch is not connected."
            ],
            missing_information=_dedupe(
                missing
                if not raw_inst.get("order_reference")
                else [item for item in missing if item != "order_reference"]
            ),
        )

    return VerificationFindingResponse(
        status=VerificationStatus.UNAVAILABLE,
        verification_type=VerificationType.INSTALLATION,
        case_reference=case.case_reference,
        evidence_summary=(
            "No company installation or technician dispatch record is available for this case."
        ),
        evidence_source="none",
        evidence_timestamp=None,
        is_mock_source=False,
        source_mode="unavailable",
        customer_claim_summary=claim,
        company_record_summary=None,
        limitations=[
            "Field-service and installation history system is unavailable; customer "
            "allegations cannot be verified against dispatch logs."
        ],
        missing_information=_dedupe([*missing, "technician_id", "installation_record"]),
    )


def verify_service_history(session: Session, case: Case) -> VerificationFindingResponse:
    """Verify prior service, repair, and cross-case history for the customer within tenant scope."""
    messages = _ordered_messages(case)
    text = _merged_text(messages)
    claim = _latest_customer_claim(case, messages)
    missing = _base_missing_info(case, include_order=True)

    raw_service, msg_ts = _extract_metadata_record(
        messages, "mock_service_history", "service_history"
    )
    mock_tickets: list[dict[str, Any]] = []
    if isinstance(raw_service, list):
        mock_tickets = [item for item in raw_service if isinstance(item, dict)]
    elif isinstance(raw_service, dict):
        nested = raw_service.get("records")
        if isinstance(nested, list):
            mock_tickets = [item for item in nested if isinstance(item, dict)]
        else:
            mock_tickets = [raw_service]

    prior_cases: list[Case] = []
    if case.customer_id is not None:
        prior_cases = list(
            session.scalars(
                select(Case)
                .where(
                    Case.tenant_id == case.tenant_id,
                    Case.customer_id == case.customer_id,
                    Case.id != case.id,
                )
                .order_by(Case.first_received_at.asc())
            ).all()
        )

    claims_no_prior_service = any(
        phrase in text
        for phrase in (
            "first time",
            "never repaired",
            "never serviced",
            "brand new",
            "no prior service",
            "never been serviced",
        )
    )

    if mock_tickets:
        latest_ts = msg_ts
        for ticket in mock_tickets:
            latest_ts = _parse_optional_timestamp(
                ticket.get("service_date") or ticket.get("completed_at"),
                latest_ts,
            )
        has_prior_service = any(
            str(ticket.get("status") or ticket.get("service_type") or "").lower()
            in {"completed", "repaired", "replaced", "serviced", "closed", "warranty_repair"}
            for ticket in mock_tickets
        )
        contradiction = claims_no_prior_service and (has_prior_service or len(prior_cases) > 0)
        return VerificationFindingResponse(
            status=(
                VerificationStatus.CONTRADICTED
                if contradiction
                else VerificationStatus.VERIFIED
            ),
            verification_type=VerificationType.SERVICE_HISTORY,
            case_reference=case.case_reference,
            evidence_summary=(
                f"Mock service history lists {len(mock_tickets)} service ticket(s) "
                f"(and {len(prior_cases)} prior case(s)), contradicting the customer's claim "
                "of no prior repair/service."
                if contradiction
                else (
                    f"Mock service history retrieved {len(mock_tickets)} ticket(s) and "
                    f"{len(prior_cases)} prior tenant case(s) for this customer."
                )
            ),
            evidence_source="mock_service_history",
            evidence_timestamp=latest_ts,
            is_mock_source=True,
            source_mode="mock_adapter",
            customer_claim_summary=claim,
            company_record_summary={
                "mock_service_tickets": mock_tickets,
                "prior_case_references": [c.case_reference for c in prior_cases],
            },
            limitations=[
                "Service tickets come from non-live mock records; external CRM/warranty "
                "ERP is not connected."
            ],
            missing_information=missing,
        )

    if prior_cases:
        contradiction = claims_no_prior_service
        return VerificationFindingResponse(
            status=(
                VerificationStatus.CONTRADICTED
                if contradiction
                else VerificationStatus.VERIFIED
            ),
            verification_type=VerificationType.SERVICE_HISTORY,
            case_reference=case.case_reference,
            evidence_summary=(
                f"Internal tenant case history shows {len(prior_cases)} prior case(s) "
                f"({', '.join(c.case_reference for c in prior_cases)}), contradicting the claim "
                "of no prior issue/service."
                if contradiction
                else (
                    f"Internal tenant case history shows {len(prior_cases)} prior case(s): "
                    f"{', '.join(c.case_reference for c in prior_cases)}."
                )
            ),
            evidence_source="case_database",
            evidence_timestamp=prior_cases[-1].last_received_at,
            is_mock_source=False,
            source_mode="internal_case_database",
            customer_claim_summary=claim,
            company_record_summary={
                "prior_cases": [
                    {
                        "case_reference": c.case_reference,
                        "category": c.category.value,
                        "status": c.status.value,
                        "last_received_at": c.last_received_at.isoformat(),
                    }
                    for c in prior_cases
                ]
            },
            limitations=[
                "Derived strictly from QueueMind internal case history; external "
                "CRM/warranty service systems are not connected."
            ],
            missing_information=_dedupe([*missing, "external_crm_service_history"]),
        )

    if case.customer is not None and not _has_verified_identity(case):
        return VerificationFindingResponse(
            status=VerificationStatus.UNVERIFIED,
            verification_type=VerificationType.SERVICE_HISTORY,
            case_reference=case.case_reference,
            evidence_summary=(
                "Customer identity is unverified and no service-history records "
                "are linked to this case."
            ),
            evidence_source="case_database",
            evidence_timestamp=case.last_received_at,
            is_mock_source=False,
            source_mode="internal_case_database",
            customer_claim_summary=claim,
            company_record_summary={"identity_verified": False},
            limitations=[
                "Unverified channel identity prevents reliable matching across "
                "customer service history.",
                "External CRM/service-history integration is not connected.",
            ],
            missing_information=_dedupe([*missing, "service_history_record"]),
        )

    return VerificationFindingResponse(
        status=VerificationStatus.UNAVAILABLE,
        verification_type=VerificationType.SERVICE_HISTORY,
        case_reference=case.case_reference,
        evidence_summary=(
            "No prior service history or CRM service records are available for this case."
        ),
        evidence_source="none",
        evidence_timestamp=None,
        is_mock_source=False,
        source_mode="unavailable",
        customer_claim_summary=claim,
        company_record_summary=None,
        limitations=[
            "External CRM and warranty service-history systems are not connected."
        ],
        missing_information=_dedupe([*missing, "service_history_record"]),
    )
