"""Unit and API integration tests for deterministic QueueMind verification services."""

from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.db.models import (
    Approval,
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    CustomerIdentity,
    ExternalActionExecution,
    Tenant,
)
from queuemind.db.session import DEFAULT_TENANT_ID, get_db
from queuemind.enums import (
    ApprovalStatus,
    CaseCategory,
    CaseStatus,
    Channel,
    ExternalActionStatus,
    Priority,
    RelationshipType,
    UserRole,
    VerificationStatus,
    VerificationType,
)
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from queuemind.verification.service import (
    verify_installation_history,
    verify_order_record,
    verify_refund_status,
    verify_service_history,
)
from scripts.seed import seed_database


@dataclass
class VerificationApiContext:
    client: TestClient
    session_factory: sessionmaker[Session]
    tenant_a_agent_headers: dict[str, str]
    tenant_b_admin_headers: dict[str, str]
    tenant_b_id: UUID


@pytest.fixture()
def verification_ctx(
    db_session_factory: sessionmaker[Session],
) -> Generator[VerificationApiContext, None, None]:
    """Build isolated multi-tenant TestClient with seeded default fixtures."""
    tenant_b_id = uuid4()
    with db_session_factory() as session:
        seed_database(session)
        agent_a = create_user(
            session,
            username="verify-agent-a",
            display_name="Verify Agent A",
            password="VerifyPasswordA!123",
            role=UserRole.SUPPORT_AGENT,
        )
        tenant_b = Tenant(
            id=tenant_b_id,
            slug="verify-tenant-b",
            name="Verify Tenant B",
            is_active=True,
        )
        session.add(tenant_b)
        session.flush()
        admin_b = create_user(
            session,
            tenant_id=tenant_b_id,
            username="verify-admin-b",
            display_name="Verify Admin B",
            password="VerifyPasswordB!123",
            role=UserRole.ADMIN,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    token_a = create_access_token(
        user_id=agent_a.id,
        tenant_id=agent_a.tenant_id,
        username=agent_a.username,
        role=agent_a.role,
    )
    token_b = create_access_token(
        user_id=admin_b.id,
        tenant_id=admin_b.tenant_id,
        username=admin_b.username,
        role=admin_b.role,
    )

    with TestClient(app) as client:
        yield VerificationApiContext(
            client=client,
            session_factory=db_session_factory,
            tenant_a_agent_headers={"Authorization": f"Bearer {token_a}"},
            tenant_b_admin_headers={"Authorization": f"Bearer {token_b}"},
            tenant_b_id=tenant_b_id,
        )


def _create_case_with_message(
    session: Session,
    *,
    tenant_id: UUID = DEFAULT_TENANT_ID,
    case_reference: str,
    customer_id: UUID | None = None,
    verified_identity: bool = True,
    order_reference: str | None = "ORD-9001",
    category: CaseCategory = CaseCategory.GENERAL,
    raw_text: str,
    metadata: dict[str, object] | None = None,
) -> Case:
    now = datetime.now(UTC)
    if customer_id is None:
        customer = Customer(tenant_id=tenant_id, display_name=f"Customer {case_reference}")
        session.add(customer)
        session.flush()
        session.add(
            CustomerIdentity(
                tenant_id=tenant_id,
                customer_id=customer.id,
                channel=Channel.EMAIL,
                external_identifier=f"{case_reference.lower()}@example.com",
                verified=verified_identity,
            )
        )
        session.flush()
        customer_id = customer.id

    msg = ComplaintMessage(
        tenant_id=tenant_id,
        channel=Channel.EMAIL,
        customer_id=customer_id,
        sender_name=f"Sender {case_reference}",
        sender_identifier=f"{case_reference.lower()}@example.com",
        raw_text=raw_text,
        received_at=now,
        metadata_=metadata or {},
    )
    session.add(msg)
    session.flush()

    case = Case(
        tenant_id=tenant_id,
        case_reference=case_reference,
        customer_id=customer_id,
        title=f"Verification Case {case_reference}",
        description=raw_text,
        category=category,
        status=CaseStatus.NEW,
        priority=Priority.P3_NORMAL,
        order_reference=order_reference,
        latest_customer_request=raw_text,
        first_received_at=now,
        last_received_at=now,
    )
    session.add(case)
    session.flush()

    session.add(
        CaseMessage(
            case_id=case.id,
            message_id=msg.id,
            relationship_type=RelationshipType.PRIMARY,
        )
    )
    session.commit()
    return case


def test_order_verification_verified_contradicted_and_unavailable(
    verification_ctx: VerificationApiContext,
) -> None:
    with verification_ctx.session_factory() as session:
        contradicted = _create_case_with_message(
            session,
            case_reference="CASE-V-ORD-1",
            order_reference="88901",
            category=CaseCategory.DELIVERY,
            raw_text="My order #88901 was never delivered!",
            metadata={
                "mock_order_record": {
                    "order_reference": "88901",
                    "delivery_status": "delivered",
                    "delivered_at": "2025-05-09T14:20:00Z",
                    "verification_source": "mock_oms_record",
                }
            },
        )
        verified = _create_case_with_message(
            session,
            case_reference="CASE-V-ORD-2",
            order_reference="88902",
            category=CaseCategory.DELIVERY,
            raw_text="Where is order #88902?",
            metadata={
                "mock_order_record": {
                    "order_reference": "88902",
                    "delivery_status": "in_transit",
                    "updated_at": "2025-05-10T09:00:00Z",
                }
            },
        )
        contradicted_finding = verify_order_record(session, contradicted)
        verified_finding = verify_order_record(session, verified)

    assert contradicted_finding.status == VerificationStatus.CONTRADICTED
    assert contradicted_finding.verification_type == VerificationType.ORDER
    assert contradicted_finding.is_mock_source is True
    assert contradicted_finding.source_mode == "mock_adapter"
    assert contradicted_finding.evidence_timestamp is not None
    assert "contradicting" in contradicted_finding.evidence_summary.lower()

    assert verified_finding.status == VerificationStatus.VERIFIED
    assert verified_finding.is_mock_source is True
    assert verified_finding.company_record_summary is not None

    # Seeded CASE-0001 has order_reference="88213" but no live/mock OMS record
    resp = verification_ctx.client.get(
        "/cases/CASE-0001/verification/order",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unavailable"
    assert body["verification_type"] == "order"
    assert body["is_mock_source"] is False
    assert body["source_mode"] == "unavailable"
    assert "oms_order_record" in body["missing_information"]


def test_refund_verification_mock_execution_unverified_and_contradicted(
    verification_ctx: VerificationApiContext,
) -> None:
    # Seeded CASE-0004 (Mohit Jain) has ambiguous mock_company_record
    mohit_resp = verification_ctx.client.get(
        "/cases/CASE-0004/verification/refund",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert mohit_resp.status_code == 200
    mohit_body = mohit_resp.json()
    assert mohit_body["status"] == "unverified"
    assert mohit_body["is_mock_source"] is True
    assert mohit_body["source_mode"] == "mock_adapter"
    assert "cannot confirm bank receipt" in mohit_body["evidence_summary"].lower()

    # Seeded CASE-0003 has no refund record
    lakshmi_resp = verification_ctx.client.get(
        "/cases/CASE-0003/verification/refund",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert lakshmi_resp.status_code == 200
    assert lakshmi_resp.json()["status"] == "unavailable"
    assert lakshmi_resp.json()["is_mock_source"] is False

    with verification_ctx.session_factory() as session:
        exec_case = _create_case_with_message(
            session,
            case_reference="CASE-V-REF-1",
            order_reference="88911",
            category=CaseCategory.REFUND,
            raw_text="Please check my refund status for 88911.",
        )
        approval = Approval(
            tenant_id=DEFAULT_TENANT_ID,
            case_id=exec_case.id,
            action_type="refund_execution",
            proposed_action={"order_reference": "88911", "amount": 2499},
            status=ApprovalStatus.APPROVED,
            requested_by="verify-agent-a",
            reviewed_by="verify-mgr",
        )
        session.add(approval)
        session.flush()
        session.add(
            ExternalActionExecution(
                tenant_id=DEFAULT_TENANT_ID,
                case_id=exec_case.id,
                approval_id=approval.id,
                action_type="refund_execution",
                adapter_name="payment_refund",
                idempotency_key="idem-verify-refund-1",
                status=ExternalActionStatus.EXECUTION_SUCCEEDED,
                request_payload={"order_reference": "88911"},
                response_payload={
                    "external_reference": "MOCK-REF-88911",
                    "real_side_effect": False,
                    "gateway": "mock",
                },
                initiated_by="verify-mgr",
                completed_at=datetime.now(UTC),
            )
        )
        contradicted_refund = _create_case_with_message(
            session,
            case_reference="CASE-V-REF-2",
            order_reference="88912",
            category=CaseCategory.REFUND,
            raw_text="You already refunded me? Why does the email say something else?",
            metadata={
                "mock_refund_record": {
                    "refund_status": "rejected",
                    "refund_reference": "REF-991",
                    "month_year_specified": True,
                }
            },
        )
        session.commit()

        exec_finding = verify_refund_status(session, exec_case)
        contra_finding = verify_refund_status(session, contradicted_refund)

    assert exec_finding.status == VerificationStatus.VERIFIED
    assert exec_finding.is_mock_source is True
    assert exec_finding.evidence_source == "payment_refund"
    assert "cannot confirm bank account receipt" in exec_finding.evidence_summary.lower()
    assert any("bank account" in lim.lower() for lim in exec_finding.limitations)

    assert contra_finding.status == VerificationStatus.CONTRADICTED
    assert contra_finding.is_mock_source is True


def test_installation_verification_contradicted_verified_and_unavailable(
    verification_ctx: VerificationApiContext,
) -> None:
    # Seeded CASE-0005 has no installation record -> unavailable
    sam_resp = verification_ctx.client.get(
        "/cases/CASE-0005/verification/installation",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert sam_resp.status_code == 200
    sam_body = sam_resp.json()
    assert sam_body["status"] == "unavailable"
    assert sam_body["verification_type"] == "installation"
    assert "technician_id" in sam_body["missing_information"]
    assert "installation_record" in sam_body["missing_information"]

    with verification_ctx.session_factory() as session:
        contradicted_inst = _create_case_with_message(
            session,
            case_reference="CASE-V-INST-1",
            order_reference="88920",
            category=CaseCategory.INSTALLATION,
            raw_text="Technician demanded extra cash during installation!",
            metadata={
                "mock_installation_record": {
                    "status": "completed",
                    "technician_id": "TECH-44",
                    "official_fee": 0.0,
                    "completed_at": "2025-05-08T11:30:00Z",
                }
            },
        )
        verified_inst = _create_case_with_message(
            session,
            case_reference="CASE-V-INST-2",
            order_reference="88921",
            category=CaseCategory.INSTALLATION,
            raw_text="Confirm whether installation visit happened.",
            metadata={
                "mock_installation_record": {
                    "status": "completed",
                    "technician_id": "TECH-9",
                    "official_fee": 499.0,
                    "completed_at": "2025-05-08T15:00:00Z",
                }
            },
        )
        contradicted_finding = verify_installation_history(session, contradicted_inst)
        verified_finding = verify_installation_history(session, verified_inst)

    assert contradicted_finding.status == VerificationStatus.CONTRADICTED
    assert contradicted_finding.is_mock_source is True
    assert verified_finding.status == VerificationStatus.VERIFIED
    assert verified_finding.is_mock_source is True
    assert "TECH-9" in verified_finding.evidence_summary


def test_service_history_verification_mock_sql_unverified_and_tenant_isolation(
    verification_ctx: VerificationApiContext,
) -> None:
    # Seeded CASE-0002 (@divya.cooks) has unverified identity & no service record -> unverified
    divya_resp = verification_ctx.client.get(
        "/cases/CASE-0002/verification/service-history",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert divya_resp.status_code == 200
    divya_body = divya_resp.json()
    assert divya_body["status"] == "unverified"
    assert divya_body["source_mode"] == "internal_case_database"
    assert divya_body["is_mock_source"] is False
    assert "verified_customer_identity" in divya_body["missing_information"]

    with verification_ctx.session_factory() as session:
        prior_cust = Customer(tenant_id=DEFAULT_TENANT_ID, display_name="Repeat Customer")
        session.add(prior_cust)
        session.flush()
        session.add(
            CustomerIdentity(
                tenant_id=DEFAULT_TENANT_ID,
                customer_id=prior_cust.id,
                channel=Channel.EMAIL,
                external_identifier="repeat@example.com",
                verified=True,
            )
        )
        session.flush()

        earlier_case = _create_case_with_message(
            session,
            case_reference="CASE-V-SRV-OLD",
            customer_id=prior_cust.id,
            raw_text="Previous heater valve repair ticket.",
        )
        # Ensure distinct timestamp order
        earlier_case.first_received_at = earlier_case.first_received_at - timedelta(days=30)
        earlier_case.last_received_at = earlier_case.last_received_at - timedelta(days=30)
        session.commit()

        # Add a Tenant B case and assert Tenant A never observes cross-tenant records
        _create_case_with_message(
            session,
            tenant_id=verification_ctx.tenant_b_id,
            case_reference="CASE-B-VERIFY-SECRET",
            raw_text="Confidential tenant B case",
        )

        new_case = _create_case_with_message(
            session,
            case_reference="CASE-V-SRV-NEW",
            customer_id=prior_cust.id,
            raw_text="This is brand new, first time having an issue, never serviced before!",
        )
        sql_contra = verify_service_history(session, new_case)

        mock_srv_case = _create_case_with_message(
            session,
            case_reference="CASE-V-SRV-MOCK",
            raw_text="It was never repaired before.",
            metadata={
                "mock_service_history": [
                    {
                        "ticket_id": "SRV-102",
                        "status": "completed",
                        "service_date": "2025-03-01T10:00:00Z",
                    }
                ]
            },
        )
        mock_contra = verify_service_history(session, mock_srv_case)

    assert sql_contra.status == VerificationStatus.CONTRADICTED
    assert sql_contra.source_mode == "internal_case_database"
    assert sql_contra.is_mock_source is False
    assert "CASE-V-SRV-OLD" in sql_contra.evidence_summary
    assert "CASE-B-VERIFY-SECRET" not in sql_contra.evidence_summary

    assert mock_contra.status == VerificationStatus.CONTRADICTED
    assert mock_contra.source_mode == "mock_adapter"
    assert mock_contra.is_mock_source is True

    # API check for CASE-V-SRV-NEW
    srv_resp = verification_ctx.client.get(
        "/cases/CASE-V-SRV-NEW/verification/service-history",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert srv_resp.status_code == 200
    assert srv_resp.json()["status"] == "contradicted"


def test_verification_routes_enforce_auth_tenant_isolation_and_read_only(
    verification_ctx: VerificationApiContext,
) -> None:
    domains = ("order", "refund", "installation", "service-history")

    # 1. Unauthenticated access -> 401
    for domain in domains:
        unauth = verification_ctx.client.get(f"/cases/CASE-0001/verification/{domain}")
        assert unauth.status_code == 401

    # 2. Cross-tenant access -> 404 (Tenant B admin cannot query Tenant A cases)
    for domain in domains:
        cross_tenant = verification_ctx.client.get(
            f"/cases/CASE-0001/verification/{domain}",
            headers=verification_ctx.tenant_b_admin_headers,
        )
        assert cross_tenant.status_code == 404

    # 3. Nonexistent case -> 404
    missing = verification_ctx.client.get(
        "/cases/CASE-9999/verification/order",
        headers=verification_ctx.tenant_a_agent_headers,
    )
    assert missing.status_code == 404

    # 4. Read-only endpoints reject state-changing HTTP methods -> 405
    for domain in domains:
        for method in ("POST", "PATCH", "DELETE"):
            mut = verification_ctx.client.request(
                method,
                f"/cases/CASE-0001/verification/{domain}",
                headers=verification_ctx.tenant_a_agent_headers,
            )
            assert mut.status_code == 405

    # Confirm Tenant A has unmodified case status after verification queries
    with verification_ctx.session_factory() as session:
        case_row = session.scalar(
            select(Case).where(Case.case_reference == "CASE-0001")
        )
        assert case_row is not None
        assert case_row.status == CaseStatus.NEW
