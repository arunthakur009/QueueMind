"""Production-hardened FastAPI backend for QueueMind AI."""

import time
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, inspect, or_, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from queuemind.audit import record_audit_event, verify_audit_chain
from queuemind.config import get_settings
from queuemind.db.base import utc_now
from queuemind.db.models import (
    Approval,
    AuditLog,
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    ExternalActionExecution,
    Tenant,
    User,
)
from queuemind.db.session import get_db, get_engine
from queuemind.enums import ActorType, ApprovalStatus, CaseCategory, CaseStatus, Priority, UserRole
from queuemind.integrations import (
    DEFAULT_ADAPTER_REGISTRY,
    ActionConflictError,
    ActionForbiddenError,
    ActionNotFoundError,
    ActionValidationError,
    execute_approved_action,
    list_case_executions,
)
from queuemind.intelligence.assessment_service import (
    CaseNotFoundError,
    assess_case,
    evaluate_case_messages,
)
from queuemind.intelligence.intent_guard import (
    as_utc,
    evaluate_fulfillment_action_guard,
)
from queuemind.observability import (
    configure_logging,
    get_logger,
    metrics_registry,
    reset_correlation_id,
    sanitize_log_text,
    set_correlation_id,
)
from queuemind.schemas.api import (
    ApprovalDecisionRequest,
    ApprovalQueueItem,
    ApprovalRequestCreate,
    AssessCaseResponse,
    AuditLogDetailRead,
    AuditLogListResponse,
    AuditVerificationResponse,
    AuthTokenRequest,
    AuthTokenResponse,
    CaseAssignRequest,
    CaseDetailResponse,
    CaseMessageDetail,
    CaseStatusUpdateRequest,
    ExternalActionExecuteRequest,
    ExternalActionExecutionRead,
    HealthResponse,
    PrincipalResponse,
    QueueItemResponse,
    QueueSummaryResponse,
    ReadyResponse,
    UserCreateRequest,
    UserRead,
    VerificationFindingResponse,
)
from queuemind.schemas.case import CaseRead
from queuemind.schemas.complaint import ComplaintMessageRead
from queuemind.schemas.customer import CustomerRead
from queuemind.schemas.governance import ApprovalRead
from queuemind.schemas.risk import RiskAssessmentRead
from queuemind.security.dependencies import (
    AuthenticatedPrincipal,
    get_current_principal,
    require_roles,
)
from queuemind.security.passwords import verify_password
from queuemind.security.rate_limit import SlidingWindowRateLimiter
from queuemind.security.tokens import create_access_token
from queuemind.security.users import UserAlreadyExistsError, create_user
from queuemind.verification import (
    verify_installation_history,
    verify_order_record,
    verify_refund_status,
    verify_service_history,
)

PRIORITY_ORDER: dict[Priority, int] = {
    Priority.P0_CRITICAL: 0,
    Priority.P1_HIGH: 1,
    Priority.P2_ELEVATED: 2,
    Priority.P3_NORMAL: 3,
    Priority.P4_LOW: 4,
    Priority.UNCLASSIFIED: 5,
}

APPROVAL_DECISION_ROLES = frozenset(
    {UserRole.SUPPORT_MANAGER, UserRole.OPS_LEAD, UserRole.ADMIN}
)

ALLOWED_CASE_STATUS_TRANSITIONS: dict[CaseStatus, frozenset[CaseStatus]] = {
    CaseStatus.NEW: frozenset(
        {
            CaseStatus.TRIAGED,
            CaseStatus.ASSIGNED,
            CaseStatus.IN_PROGRESS,
            CaseStatus.AWAITING_CUSTOMER,
            CaseStatus.AWAITING_APPROVAL,
            CaseStatus.ESCALATED,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.TRIAGED: frozenset(
        {
            CaseStatus.ASSIGNED,
            CaseStatus.IN_PROGRESS,
            CaseStatus.AWAITING_CUSTOMER,
            CaseStatus.AWAITING_APPROVAL,
            CaseStatus.ESCALATED,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.ASSIGNED: frozenset(
        {
            CaseStatus.TRIAGED,
            CaseStatus.IN_PROGRESS,
            CaseStatus.AWAITING_CUSTOMER,
            CaseStatus.AWAITING_APPROVAL,
            CaseStatus.ESCALATED,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.IN_PROGRESS: frozenset(
        {
            CaseStatus.TRIAGED,
            CaseStatus.ASSIGNED,
            CaseStatus.AWAITING_CUSTOMER,
            CaseStatus.AWAITING_APPROVAL,
            CaseStatus.ESCALATED,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.AWAITING_CUSTOMER: frozenset(
        {
            CaseStatus.TRIAGED,
            CaseStatus.ASSIGNED,
            CaseStatus.IN_PROGRESS,
            CaseStatus.AWAITING_APPROVAL,
            CaseStatus.ESCALATED,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.AWAITING_APPROVAL: frozenset(
        {
            CaseStatus.TRIAGED,
            CaseStatus.ASSIGNED,
            CaseStatus.IN_PROGRESS,
            CaseStatus.AWAITING_CUSTOMER,
            CaseStatus.ESCALATED,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.ESCALATED: frozenset(
        {
            CaseStatus.IN_PROGRESS,
            CaseStatus.AWAITING_CUSTOMER,
            CaseStatus.AWAITING_APPROVAL,
            CaseStatus.RESOLVED,
            CaseStatus.CLOSED,
        }
    ),
    CaseStatus.RESOLVED: frozenset({CaseStatus.CLOSED}),
    CaseStatus.CLOSED: frozenset(),
}

DbSession = Annotated[Session, Depends(get_db)]
CurrentPrincipal = Annotated[AuthenticatedPrincipal, Depends(get_current_principal)]
ApproverPrincipal = Annotated[
    AuthenticatedPrincipal,
    Depends(require_roles(UserRole.SUPPORT_MANAGER, UserRole.OPS_LEAD, UserRole.ADMIN)),
]
OpsOrAdminPrincipal = Annotated[
    AuthenticatedPrincipal,
    Depends(require_roles(UserRole.OPS_LEAD, UserRole.ADMIN)),
]
AdminPrincipal = Annotated[
    AuthenticatedPrincipal,
    Depends(require_roles(UserRole.ADMIN)),
]

logger = get_logger("queuemind.api")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    configure_logging()
    settings = get_settings()
    settings.validate_production_settings()
    logger.info("queuemind_api_starting", extra={"env": settings.env})
    try:
        yield
    finally:
        logger.info("queuemind_api_stopping")
        get_engine().dispose()


REQUIRED_SCHEMA_TABLES: frozenset[str] = frozenset(
    {
        "tenants",
        "users",
        "customers",
        "customer_identities",
        "complaint_messages",
        "cases",
        "case_messages",
        "risk_assessments",
        "approvals",
        "audit_logs",
        "external_action_executions",
    }
)


def _missing_required_tables(session: Session) -> list[str]:
    conn = session.connection()
    existing = set(inspect(conn).get_table_names())
    return sorted(REQUIRED_SCHEMA_TABLES - existing)


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or "unknown"
    if request.client and request.client.host:
        return request.client.host[:64]
    return "local"


def create_app() -> FastAPI:
    """Create and configure the QueueMind FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="QueueMind AI Backend",
        description=(
            "Production-hardened complaint intelligence, tenant-isolated case management, "
            "RBAC approvals, tamper-evident audit logging, and safe external adapter boundaries."
        ),
        version="0.4.0",
        lifespan=_lifespan,
    )
    application.state.rate_limiter = SlidingWindowRateLimiter()
    application.state.adapter_registry = DEFAULT_ADAPTER_REGISTRY

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Correlation-ID",
        ],
    )

    @application.middleware("http")
    async def request_guard_and_observability(request: Request, call_next) -> Response:
        runtime_settings = get_settings()
        raw_cid = request.headers.get("X-Correlation-ID", "").strip()
        correlation_id = raw_cid[:64] if raw_cid else uuid.uuid4().hex
        request.state.correlation_id = correlation_id
        token = set_correlation_id(correlation_id)
        started = time.perf_counter()

        try:
            content_length = request.headers.get("Content-Length")
            if content_length:
                try:
                    if int(content_length) > runtime_settings.max_request_bytes:
                        return JSONResponse(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            content={"detail": "Request payload exceeds maximum allowed size."},
                            headers={"X-Correlation-ID": correlation_id},
                        )
                except ValueError:
                    return JSONResponse(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        content={"detail": "Invalid Content-Length header."},
                        headers={"X-Correlation-ID": correlation_id},
                    )

            if request.method in {"POST", "PUT", "PATCH"}:
                body = await request.body()
                if len(body) > runtime_settings.max_request_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={"detail": "Request payload exceeds maximum allowed size."},
                        headers={"X-Correlation-ID": correlation_id},
                    )

            path = request.url.path
            if path not in {"/health", "/ready"}:
                scope = "auth" if path == "/auth/token" else "api"
                limit = (
                    runtime_settings.auth_rate_limit_requests
                    if scope == "auth"
                    else runtime_settings.rate_limit_requests
                )
                allowed, retry_after = application.state.rate_limiter.check(
                    scope=scope,
                    client_key=_client_key(request),
                    limit=limit,
                    window_seconds=runtime_settings.rate_limit_window_seconds,
                )
                if not allowed:
                    return JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content={"detail": "Rate limit exceeded. Retry later."},
                        headers={
                            "Retry-After": str(retry_after),
                            "X-Correlation-ID": correlation_id,
                        },
                    )

            response = await call_next(request)
            response.headers["X-Correlation-ID"] = correlation_id
            duration_ms = (time.perf_counter() - started) * 1000.0
            route = request.scope.get("route")
            route_path = getattr(route, "path", path)
            metrics_registry.record_request(
                method=request.method,
                path=route_path,
                status_code=response.status_code,
                duration_ms=duration_ms,
            )
            logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": route_path,
                    "status_code": response.status_code,
                    "duration_ms": round(duration_ms, 2),
                },
            )
            return response
        finally:
            reset_correlation_id(token)

    @application.exception_handler(SQLAlchemyError)
    async def sqlalchemy_exception_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        correlation_id = getattr(request.state, "correlation_id", None)
        logger.error(
            "database_error",
            extra={
                "error_type": type(exc).__name__,
                "detail": sanitize_log_text(str(exc)),
            },
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Database temporarily unavailable."},
            headers={"X-Correlation-ID": correlation_id} if correlation_id else None,
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        correlation_id = getattr(request.state, "correlation_id", None)
        logger.error(
            "unhandled_exception",
            extra={
                "error_type": type(exc).__name__,
                "detail": sanitize_log_text(str(exc)),
            },
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
            headers={"X-Correlation-ID": correlation_id} if correlation_id else None,
        )

    def _resolve_case(
        session: Session,
        case_id_or_ref: str,
        *,
        tenant_id: UUID,
        actor_id: str | None = None,
    ) -> Case:
        query = select(Case).options(
            joinedload(Case.customer).joinedload(Customer.identities),
            joinedload(Case.case_messages).joinedload(CaseMessage.message),
            joinedload(Case.risk_assessments),
            joinedload(Case.approvals),
        )
        parsed_uuid: UUID | None = None
        try:
            parsed_uuid = UUID(case_id_or_ref)
        except ValueError:
            parsed_uuid = None

        if parsed_uuid is not None:
            case = session.scalar(
                query.where(Case.id == parsed_uuid, Case.tenant_id == tenant_id)
            )
            if case is None:
                foreign_exists = session.scalar(select(Case.id).where(Case.id == parsed_uuid))
                if foreign_exists is not None:
                    record_audit_event(
                        session,
                        tenant_id=tenant_id,
                        actor_type=ActorType.HUMAN,
                        actor_id=actor_id,
                        action="CROSS_TENANT_ACCESS_BLOCKED",
                        target_type="case",
                        target_id=str(parsed_uuid),
                        details={"attempted_ref": case_id_or_ref},
                    )
                    session.commit()
        else:
            case = session.scalar(
                query.where(Case.case_reference == case_id_or_ref, Case.tenant_id == tenant_id)
            )

        if case is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Case '{case_id_or_ref}' not found.",
            )
        return case

    def _ordered_case_messages(case: Case) -> list[CaseMessageDetail]:
        links = sorted(
            case.case_messages,
            key=lambda link: (link.message.received_at, link.linked_at),
        )
        return [
            CaseMessageDetail(
                relationship_type=link.relationship_type,
                linked_at=link.linked_at,
                message=ComplaintMessageRead.model_validate(link.message),
            )
            for link in links
        ]

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health(session: DbSession) -> HealthResponse:
        session.execute(text("SELECT 1"))
        return HealthResponse(status="ok", service="queuemind-api", database_connected=True)

    @application.get("/ready", response_model=ReadyResponse, tags=["system"])
    def ready(session: DbSession) -> ReadyResponse:
        runtime_settings = get_settings()
        checks: dict[str, str] = {}
        try:
            runtime_settings.validate_production_settings()
            checks["config"] = "ok"
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Configuration check failed: {exc}",
            ) from exc

        session.execute(text("SELECT 1"))
        checks["database"] = "ok"
        missing_tables = _missing_required_tables(session)
        if missing_tables:
            checks["schema"] = f"missing:{','.join(missing_tables)}"
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Database schema is incomplete or pending migrations; "
                    "run alembic upgrade head."
                ),
            )
        checks["schema"] = "ok"
        return ReadyResponse(
            status="ready",
            service="queuemind-api",
            env=runtime_settings.env,
            database_connected=True,
            checks=checks,
        )

    @application.post("/auth/token", response_model=AuthTokenResponse, tags=["auth"])
    def issue_token(payload: AuthTokenRequest, session: DbSession) -> AuthTokenResponse:
        runtime_settings = get_settings()
        stmt = (
            select(User)
            .join(Tenant, User.tenant_id == Tenant.id)
            .where(User.username == payload.username.strip())
        )
        cleaned_tenant = payload.tenant_slug.strip() if payload.tenant_slug else ""
        if cleaned_tenant:
            stmt = stmt.where(Tenant.slug == cleaned_tenant)
        else:
            stmt = stmt.where(Tenant.slug == "default")

        user = session.scalar(stmt)
        if (
            user is None
            or not user.is_active
            or not verify_password(payload.password, user.password_hash)
        ):
            tenant_id = user.tenant_id if user is not None else get_default_tenant_id(session)
            if tenant_id is not None:
                record_audit_event(
                    session,
                    tenant_id=tenant_id,
                    actor_type=ActorType.HUMAN,
                    actor_id=payload.username.strip(),
                    action="AUTH_LOGIN_FAILURE",
                    target_type="user",
                    target_id=payload.username.strip(),
                    details={"reason": "invalid_credentials"},
                )
                session.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        tenant = session.get(Tenant, user.tenant_id)
        if tenant is None or not tenant.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Tenant is inactive.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            token = create_access_token(
                user_id=user.id,
                tenant_id=user.tenant_id,
                username=user.username,
                role=user.role,
            )
        except ValueError as exc:
            logger.error("auth_signing_config_error", extra={"error_type": type(exc).__name__})
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication signing configuration unavailable.",
            ) from exc
        record_audit_event(
            session,
            tenant_id=user.tenant_id,
            actor_type=ActorType.HUMAN,
            actor_id=user.username,
            action="AUTH_LOGIN_SUCCESS",
            target_type="user",
            target_id=str(user.id),
            details={"role": user.role.value},
        )
        session.commit()
        return AuthTokenResponse(
            access_token=token,
            expires_in=runtime_settings.token_ttl_seconds,
            user=UserRead.model_validate(user),
        )

    @application.get("/auth/me", response_model=PrincipalResponse, tags=["auth"])
    def get_me(principal: CurrentPrincipal) -> PrincipalResponse:
        return PrincipalResponse(
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            tenant_slug=principal.tenant_slug,
            username=principal.username,
            display_name=principal.display_name,
            role=principal.role,
        )

    @application.post(
        "/users",
        response_model=UserRead,
        status_code=status.HTTP_201_CREATED,
        tags=["auth"],
    )
    def provision_user(
        payload: UserCreateRequest,
        principal: AdminPrincipal,
        session: DbSession,
    ) -> UserRead:
        try:
            user = create_user(
                session,
                username=payload.username,
                display_name=payload.display_name,
                password=payload.password,
                role=payload.role,
                tenant_id=principal.tenant_id,
                actor_id=principal.username,
            )
        except UserAlreadyExistsError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        return UserRead.model_validate(user)

    @application.get("/users", response_model=list[UserRead], tags=["auth"])
    def list_tenant_users(
        principal: ApproverPrincipal,
        session: DbSession,
        role: Annotated[UserRole | None, Query()] = None,
        is_active: Annotated[bool | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[UserRead]:
        stmt = (
            select(User)
            .where(User.tenant_id == principal.tenant_id)
            .order_by(User.username.asc(), User.id.asc())
            .offset(offset)
            .limit(limit)
        )
        if role is not None:
            stmt = stmt.where(User.role == role)
        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
        users = session.scalars(stmt).all()
        return [UserRead.model_validate(u) for u in users]

    @application.get("/metrics", tags=["system"])
    def get_metrics(principal: CurrentPrincipal, session: DbSession) -> dict[str, object]:
        return metrics_registry.snapshot(session, tenant_id=principal.tenant_id)

    @application.get(
        "/audit/verify",
        response_model=AuditVerificationResponse,
        tags=["audit"],
    )
    def verify_audit(
        principal: OpsOrAdminPrincipal,
        session: DbSession,
    ) -> AuditVerificationResponse:
        result = verify_audit_chain(session, tenant_id=principal.tenant_id)
        return AuditVerificationResponse(
            valid=result.valid,
            checked_count=result.checked_count,
            errors=result.errors,
        )

    @application.get("/audit/logs", response_model=AuditLogListResponse, tags=["audit"])
    def list_audit_logs(
        principal: OpsOrAdminPrincipal,
        session: DbSession,
        action: Annotated[str | None, Query(max_length=128)] = None,
        case_id: Annotated[UUID | None, Query()] = None,
        actor_id: Annotated[str | None, Query(max_length=128)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> AuditLogListResponse:
        filters = [AuditLog.tenant_id == principal.tenant_id]
        if action and action.strip():
            filters.append(AuditLog.action == action.strip())
        if case_id is not None:
            filters.append(AuditLog.case_id == case_id)
        if actor_id and actor_id.strip():
            filters.append(AuditLog.actor_id == actor_id.strip())

        total = int(session.scalar(select(func.count(AuditLog.id)).where(*filters)) or 0)
        rows = session.scalars(
            select(AuditLog)
            .where(*filters)
            .order_by(
                AuditLog.sequence_number.desc(),
                AuditLog.created_at.desc(),
                AuditLog.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        ).all()
        return AuditLogListResponse(
            items=[AuditLogDetailRead.model_validate(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @application.get("/cases", response_model=list[CaseRead], tags=["cases"])
    def list_cases(
        principal: CurrentPrincipal,
        session: DbSession,
        priority: Annotated[Priority | None, Query()] = None,
        case_status: Annotated[CaseStatus | None, Query(alias="status")] = None,
        category: Annotated[CaseCategory | None, Query()] = None,
        assigned_team: Annotated[str | None, Query()] = None,
    ) -> list[CaseRead]:
        stmt = (
            select(Case)
            .where(Case.tenant_id == principal.tenant_id)
            .options(joinedload(Case.case_messages))
            .order_by(Case.first_received_at.asc(), Case.case_reference.asc())
        )
        if priority is not None:
            stmt = stmt.where(Case.priority == priority)
        if case_status is not None:
            stmt = stmt.where(Case.status == case_status)
        if category is not None:
            stmt = stmt.where(Case.category == category)
        if assigned_team is not None:
            stmt = stmt.where(Case.assigned_team == assigned_team)

        cases = session.scalars(stmt).unique().all()
        return [CaseRead.model_validate(c) for c in cases]

    @application.get("/cases/{case_id}", response_model=CaseDetailResponse, tags=["cases"])
    def get_case_details(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> CaseDetailResponse:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        assessments = sorted(case.risk_assessments, key=lambda a: a.assessed_at, reverse=True)
        approvals = sorted(case.approvals, key=lambda a: a.created_at, reverse=True)
        return CaseDetailResponse(
            case=CaseRead.model_validate(case),
            customer=CustomerRead.model_validate(case.customer) if case.customer else None,
            messages=_ordered_case_messages(case),
            assessments=[RiskAssessmentRead.model_validate(a) for a in assessments],
            approvals=[ApprovalRead.model_validate(a) for a in approvals],
        )

    @application.get(
        "/cases/{case_id}/messages",
        response_model=list[CaseMessageDetail],
        tags=["cases"],
    )
    def get_case_messages(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> list[CaseMessageDetail]:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        return _ordered_case_messages(case)

    @application.post(
        "/cases/{case_id}/assess",
        response_model=AssessCaseResponse,
        tags=["intelligence"],
    )
    def assess_case_endpoint(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> AssessCaseResponse:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        try:
            assessment = assess_case(session, case.id)
        except CaseNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

        refreshed = _resolve_case(
            session, str(case.id), tenant_id=principal.tenant_id, actor_id=principal.username
        )
        computed = evaluate_case_messages(refreshed)
        return AssessCaseResponse(
            case=CaseRead.model_validate(refreshed),
            assessment=RiskAssessmentRead.model_validate(assessment),
            category=computed.category,
            applied_override=computed.applied_override,
            score_breakdown=computed.score_breakdown,
        )

    @application.get(
        "/cases/{case_id}/assessments",
        response_model=list[RiskAssessmentRead],
        tags=["intelligence"],
    )
    def get_case_assessments(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> list[RiskAssessmentRead]:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        assessments = sorted(case.risk_assessments, key=lambda a: a.assessed_at, reverse=True)
        return [RiskAssessmentRead.model_validate(a) for a in assessments]

    @application.get(
        "/cases/{case_id}/audit",
        response_model=list[AuditLogDetailRead],
        tags=["audit"],
    )
    def get_case_audit_logs(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> list[AuditLogDetailRead]:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        rows = session.scalars(
            select(AuditLog)
            .where(AuditLog.tenant_id == principal.tenant_id, AuditLog.case_id == case.id)
            .order_by(
                AuditLog.sequence_number.asc(),
                AuditLog.created_at.asc(),
                AuditLog.id.asc(),
            )
        ).all()
        return [AuditLogDetailRead.model_validate(r) for r in rows]

    @application.post(
        "/cases/{case_id}/assign",
        response_model=CaseRead,
        tags=["cases"],
    )
    def assign_case(
        case_id: str,
        payload: CaseAssignRequest,
        principal: ApproverPrincipal,
        session: DbSession,
    ) -> CaseRead:
        if not payload.model_fields_set:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="At least one of assigned_team or assigned_agent must be specified.",
            )

        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        if case.status == CaseStatus.CLOSED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Case '{case.case_reference}' is CLOSED and cannot be reassigned.",
            )

        updates: dict[str, object] = {}
        if "assigned_team" in payload.model_fields_set:
            updates["assigned_team"] = (
                payload.assigned_team.value if payload.assigned_team is not None else None
            )

        if "assigned_agent" in payload.model_fields_set:
            if payload.assigned_agent is None:
                updates["assigned_agent"] = None
            else:
                target_username = payload.assigned_agent.strip()
                target_user = session.scalar(
                    select(User).where(
                        User.tenant_id == principal.tenant_id,
                        User.username == target_username,
                    )
                )
                if target_user is None:
                    foreign_user = session.scalar(
                        select(User.id).where(User.username == target_username).limit(1)
                    )
                    if foreign_user is not None:
                        record_audit_event(
                            session,
                            tenant_id=principal.tenant_id,
                            case_id=case.id,
                            actor_type=ActorType.HUMAN,
                            actor_id=principal.username,
                            action="CASE_ASSIGN_CROSS_TENANT_BLOCKED",
                            target_type="case",
                            target_id=case.case_reference,
                            details={"attempted_agent": target_username},
                        )
                        session.commit()
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Assignee '{target_username}' not found in this tenant.",
                    )
                if not target_user.is_active:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Assignee '{target_username}' is inactive.",
                    )
                updates["assigned_agent"] = target_user.username

        prev_team = case.assigned_team
        prev_agent = case.assigned_agent
        now = utc_now()
        res = session.execute(
            update(Case)
            .where(
                Case.id == case.id,
                Case.tenant_id == principal.tenant_id,
                Case.status != CaseStatus.CLOSED,
            )
            .values(**updates, updated_at=now)
        )
        if res.rowcount != 1:
            session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Case '{case.case_reference}' could not be assigned due to "
                    "concurrent update."
                ),
            )

        record_audit_event(
            session,
            tenant_id=principal.tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id=principal.username,
            action="CASE_ASSIGNED",
            target_type="case",
            target_id=case.case_reference,
            details={
                "previous_team": prev_team,
                "previous_agent": prev_agent,
                "assigned_team": updates.get("assigned_team", prev_team),
                "assigned_agent": updates.get("assigned_agent", prev_agent),
            },
        )
        session.commit()
        refreshed = _resolve_case(
            session, str(case.id), tenant_id=principal.tenant_id, actor_id=principal.username
        )
        return CaseRead.model_validate(refreshed)

    @application.post(
        "/cases/{case_id}/status",
        response_model=CaseRead,
        tags=["cases"],
    )
    def update_case_status(
        case_id: str,
        payload: CaseStatusUpdateRequest,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> CaseRead:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        if payload.expected_status is not None and case.status != payload.expected_status:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Case '{case.case_reference}' is in status '{case.status.value}', "
                    f"expected '{payload.expected_status.value}'."
                ),
            )
        allowed_targets = ALLOWED_CASE_STATUS_TRANSITIONS.get(case.status, frozenset())
        if payload.status not in allowed_targets:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Invalid case status transition from '{case.status.value}' "
                    f"to '{payload.status.value}'."
                ),
            )

        is_high_sev_or_escalated = (
            case.priority in {Priority.P0_CRITICAL, Priority.P1_HIGH}
            or case.status == CaseStatus.ESCALATED
        )
        is_closing_status = payload.status in {CaseStatus.RESOLVED, CaseStatus.CLOSED}
        if is_high_sev_or_escalated and is_closing_status:
            if principal.role not in APPROVAL_DECISION_ROLES:
                record_audit_event(
                    session,
                    tenant_id=principal.tenant_id,
                    case_id=case.id,
                    actor_type=ActorType.HUMAN,
                    actor_id=principal.username,
                    action="CASE_STATUS_UNAUTHORIZED_ATTEMPT",
                    target_type="case",
                    target_id=case.case_reference,
                    details={
                        "current_status": case.status.value,
                        "attempted_status": payload.status.value,
                        "priority": case.priority.value,
                        "role": principal.role.value,
                    },
                )
                session.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "Only support_manager, ops_lead, or admin may resolve or close "
                        "P0/P1 or escalated cases."
                    ),
                )
            if not payload.reason or not payload.reason.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="A non-empty reason is required to resolve or close P0/P1 cases.",
                )

        now = utc_now()
        new_resolved_at = (
            case.resolved_at or now
            if payload.status in {CaseStatus.RESOLVED, CaseStatus.CLOSED}
            else case.resolved_at
        )
        previous_status = case.status
        res = session.execute(
            update(Case)
            .where(
                Case.id == case.id,
                Case.tenant_id == principal.tenant_id,
                Case.status == previous_status,
            )
            .values(status=payload.status, resolved_at=new_resolved_at, updated_at=now)
        )
        if res.rowcount != 1:
            session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Case '{case.case_reference}' status changed concurrently.",
            )

        record_audit_event(
            session,
            tenant_id=principal.tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id=principal.username,
            action="CASE_STATUS_UPDATED",
            target_type="case",
            target_id=case.case_reference,
            details={
                "previous_status": previous_status.value,
                "new_status": payload.status.value,
                "priority": case.priority.value,
                "reason": payload.reason.strip() if payload.reason else None,
            },
        )
        session.commit()
        refreshed = _resolve_case(
            session, str(case.id), tenant_id=principal.tenant_id, actor_id=principal.username
        )
        return CaseRead.model_validate(refreshed)

    @application.get("/queue", response_model=list[QueueItemResponse], tags=["queue"])
    def get_priority_queue(
        principal: CurrentPrincipal,
        session: DbSession,
        priority: Annotated[Priority | None, Query()] = None,
        case_status: Annotated[CaseStatus | None, Query(alias="status")] = None,
        category: Annotated[CaseCategory | None, Query()] = None,
        search: Annotated[str | None, Query(max_length=128)] = None,
    ) -> list[QueueItemResponse]:
        stmt = (
            select(Case)
            .outerjoin(Case.customer)
            .where(Case.tenant_id == principal.tenant_id)
            .options(
                joinedload(Case.customer),
                joinedload(Case.case_messages),
                joinedload(Case.risk_assessments),
            )
        )
        if priority is not None:
            stmt = stmt.where(Case.priority == priority)
        if case_status is not None:
            stmt = stmt.where(Case.status == case_status)
        if category is not None:
            stmt = stmt.where(Case.category == category)
        if search is not None and search.strip():
            escaped = (
                search.strip()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            stmt = stmt.where(
                or_(
                    Case.case_reference.ilike(pattern, escape="\\"),
                    Case.title.ilike(pattern, escape="\\"),
                    Case.order_reference.ilike(pattern, escape="\\"),
                    Case.product_name.ilike(pattern, escape="\\"),
                    Customer.display_name.ilike(pattern, escape="\\"),
                )
            )

        cases = session.scalars(stmt).unique().all()
        sorted_cases = sorted(
            cases,
            key=lambda c: (
                PRIORITY_ORDER.get(c.priority, 99),
                c.first_received_at,
                c.case_reference,
            ),
        )
        items: list[QueueItemResponse] = []
        for c in sorted_cases:
            latest = (
                max(c.risk_assessments, key=lambda a: a.assessed_at)
                if c.risk_assessments
                else None
            )
            items.append(
                QueueItemResponse(
                    case=CaseRead.model_validate(c),
                    customer_name=c.customer.display_name if c.customer else None,
                    message_count=len(c.case_messages),
                    latest_assessment=(
                        RiskAssessmentRead.model_validate(latest) if latest else None
                    ),
                )
            )
        return items

    @application.get(
        "/analytics/summary",
        response_model=QueueSummaryResponse,
        tags=["analytics"],
    )
    def get_queue_summary(
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> QueueSummaryResponse:
        cases = (
            session.scalars(
                select(Case)
                .where(Case.tenant_id == principal.tenant_id)
                .options(joinedload(Case.risk_assessments))
            )
            .unique()
            .all()
        )
        total_messages = (
            session.scalar(
                select(func.count(ComplaintMessage.id)).where(
                    ComplaintMessage.tenant_id == principal.tenant_id
                )
            )
            or 0
        )
        pending_approvals = (
            session.scalar(
                select(func.count(Approval.id)).where(
                    Approval.tenant_id == principal.tenant_id,
                    Approval.status == ApprovalStatus.PENDING,
                )
            )
            or 0
        )

        by_priority = Counter(c.priority.value for c in cases)
        by_category = Counter(c.category.value for c in cases)
        by_status = Counter(c.status.value for c in cases)

        human_review_count = 0
        for c in cases:
            if c.risk_assessments:
                latest = max(c.risk_assessments, key=lambda a: a.assessed_at)
                if latest.requires_human_review:
                    human_review_count += 1

        return QueueSummaryResponse(
            total_cases=len(cases),
            total_messages=total_messages,
            by_priority=dict(sorted(by_priority.items())),
            by_category=dict(sorted(by_category.items())),
            by_status=dict(sorted(by_status.items())),
            requires_human_review_count=human_review_count,
            pending_approvals_count=pending_approvals,
        )

    @application.get("/approvals", response_model=list[ApprovalQueueItem], tags=["approvals"])
    def list_tenant_approvals(
        principal: CurrentPrincipal,
        session: DbSession,
        approval_status: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ApprovalQueueItem]:
        stmt = (
            select(Approval, Case)
            .join(Case, Approval.case_id == Case.id)
            .where(
                Approval.tenant_id == principal.tenant_id,
                Case.tenant_id == principal.tenant_id,
            )
            .order_by(Approval.created_at.desc(), Approval.id.desc())
            .offset(offset)
            .limit(limit)
        )
        if approval_status is not None:
            stmt = stmt.where(Approval.status == approval_status)

        rows = session.execute(stmt).all()
        if not rows:
            return []

        approval_ids = [approval.id for approval, _case in rows]
        executions = session.scalars(
            select(ExternalActionExecution).where(
                ExternalActionExecution.tenant_id == principal.tenant_id,
                ExternalActionExecution.approval_id.in_(approval_ids),
            )
        ).all()
        exec_by_approval = {ex.approval_id: ex for ex in executions}

        return [
            ApprovalQueueItem(
                approval=ApprovalRead.model_validate(approval),
                case_reference=case.case_reference,
                case_title=case.title,
                case_priority=case.priority,
                case_category=case.category,
                execution=(
                    ExternalActionExecutionRead.model_validate(exec_by_approval[approval.id])
                    if approval.id in exec_by_approval
                    else None
                ),
            )
            for approval, case in rows
        ]

    @application.post(
        "/cases/{case_id}/approvals",
        response_model=ApprovalRead,
        status_code=status.HTTP_201_CREATED,
        tags=["approvals"],
    )
    def create_approval_request(
        case_id: str,
        payload: ApprovalRequestCreate,
        principal: CurrentPrincipal,
        session: DbSession,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> ApprovalRead:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        cleaned_key = idempotency_key.strip() if idempotency_key else None
        if cleaned_key == "":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Idempotency-Key header cannot be blank.",
            )

        if cleaned_key is not None:
            existing = session.scalar(
                select(Approval).where(
                    Approval.tenant_id == principal.tenant_id,
                    Approval.idempotency_key == cleaned_key,
                )
            )
            if existing is not None:
                if existing.case_id != case.id or existing.action_type != payload.action_type:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            "Idempotency-Key has already been used "
                            "for a different approval request."
                        ),
                    )
                return ApprovalRead.model_validate(existing)

        allowed, block_code, block_reason = evaluate_fulfillment_action_guard(
            case, payload.action_type
        )
        if not allowed:
            record_audit_event(
                session,
                tenant_id=principal.tenant_id,
                case_id=case.id,
                actor_type=ActorType.SYSTEM,
                actor_id="api.intent_guard",
                action="APPROVAL_BLOCKED_STALE_INTENT",
                target_type="case",
                target_id=case.case_reference,
                details={
                    "action_type": payload.action_type,
                    "block_code": block_code,
                    "reason": block_reason,
                    "requested_by_username": principal.username,
                },
            )
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=block_reason or "Customer intent no longer supports this action.",
            )

        proposed_action = dict(payload.proposed_action)
        if case.latest_customer_request and "based_on_latest_request" not in proposed_action:
            proposed_action["based_on_latest_request"] = case.latest_customer_request
        if case.last_received_at is not None and "based_on_last_received_at" not in proposed_action:
            proposed_action["based_on_last_received_at"] = as_utc(case.last_received_at).isoformat()
        if payload.expires_at is not None:
            exp_utc = (
                payload.expires_at.replace(tzinfo=UTC)
                if payload.expires_at.tzinfo is None
                else payload.expires_at.astimezone(UTC)
            )
            proposed_action["expires_at"] = exp_utc.isoformat()

        approval = Approval(
            tenant_id=principal.tenant_id,
            case_id=case.id,
            action_type=payload.action_type,
            proposed_action=proposed_action,
            idempotency_key=cleaned_key,
            status=ApprovalStatus.PENDING,
            requested_by=payload.requested_by,
        )
        session.add(approval)
        session.flush()
        record_audit_event(
            session,
            tenant_id=principal.tenant_id,
            case_id=case.id,
            actor_type=ActorType.AGENT,
            actor_id=payload.requested_by,
            action="APPROVAL_REQUESTED",
            target_type="approval",
            target_id=str(approval.id),
            details={
                "approval_id": str(approval.id),
                "action_type": payload.action_type,
                "proposed_action": proposed_action,
                "requested_by_user_id": str(principal.user_id),
                "requested_by_username": principal.username,
            },
        )
        session.commit()
        session.refresh(approval)
        return ApprovalRead.model_validate(approval)

    @application.get(
        "/cases/{case_id}/approvals",
        response_model=list[ApprovalRead],
        tags=["approvals"],
    )
    def list_case_approvals(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> list[ApprovalRead]:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        approvals = sorted(case.approvals, key=lambda a: a.created_at, reverse=True)
        return [ApprovalRead.model_validate(a) for a in approvals]

    @application.post(
        "/approvals/{approval_id}/decision",
        response_model=ApprovalRead,
        tags=["approvals"],
    )
    def decide_approval(
        approval_id: UUID,
        payload: ApprovalDecisionRequest,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> ApprovalRead:
        approval = session.scalar(
            select(Approval).where(
                Approval.id == approval_id,
                Approval.tenant_id == principal.tenant_id,
            )
        )
        if approval is None:
            foreign_exists = session.scalar(
                select(Approval.id).where(Approval.id == approval_id)
            )
            if foreign_exists is not None:
                record_audit_event(
                    session,
                    tenant_id=principal.tenant_id,
                    actor_type=ActorType.HUMAN,
                    actor_id=principal.username,
                    action="CROSS_TENANT_ACCESS_BLOCKED",
                    target_type="approval",
                    target_id=str(approval_id),
                    details={"attempted_decision": payload.decision},
                )
                session.commit()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Approval '{approval_id}' not found.",
            )

        # Look up the creating user ID to prevent same-user self-approval even when
        # requested_by carries a service/agent label.
        creation_audit = session.scalar(
            select(AuditLog)
            .where(
                AuditLog.tenant_id == principal.tenant_id,
                AuditLog.action == "APPROVAL_REQUESTED",
                AuditLog.target_id == str(approval.id),
            )
            .limit(1)
        )
        creator_user_id = (
            creation_audit.details.get("requested_by_user_id") if creation_audit else None
        )

        # Server-side RBAC: NEVER trust client-supplied reviewer_role!
        is_unauthorized_role = principal.role not in APPROVAL_DECISION_ROLES
        is_self_approval = (
            principal.username == approval.requested_by
            or (payload.reviewed_by is not None and payload.reviewed_by == approval.requested_by)
            or (creator_user_id is not None and creator_user_id == str(principal.user_id))
        )
        if is_unauthorized_role or is_self_approval:
            record_audit_event(
                session,
                tenant_id=principal.tenant_id,
                case_id=approval.case_id,
                actor_type=ActorType.HUMAN,
                actor_id=principal.username,
                action="APPROVAL_UNAUTHORIZED_ATTEMPT",
                target_type="approval",
                target_id=str(approval.id),
                details={
                    "approval_id": str(approval.id),
                    "authenticated_role": principal.role.value,
                    "claimed_role": payload.reviewer_role,
                    "self_approval_blocked": is_self_approval,
                    "attempted_decision": payload.decision,
                },
            )
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized role or self-approval attempt rejected.",
            )

        if approval.status != ApprovalStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval '{approval_id}' is already {approval.status.value}.",
            )

        raw_expires = approval.proposed_action.get("expires_at")
        if isinstance(raw_expires, str) and raw_expires:
            expires_dt = datetime.fromisoformat(raw_expires)
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=UTC)
            now = utc_now()
            if now > expires_dt:
                expired_res = session.execute(
                    update(Approval)
                    .where(
                        Approval.id == approval.id,
                        Approval.tenant_id == principal.tenant_id,
                        Approval.status == ApprovalStatus.PENDING,
                    )
                    .values(status=ApprovalStatus.CANCELLED, reviewed_at=now)
                )
                if expired_res.rowcount != 1:
                    session.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Approval '{approval_id}' was already decided concurrently.",
                    )
                record_audit_event(
                    session,
                    tenant_id=principal.tenant_id,
                    case_id=approval.case_id,
                    actor_type=ActorType.SYSTEM,
                    actor_id="governance.expiration",
                    action="APPROVAL_EXPIRED",
                    target_type="approval",
                    target_id=str(approval.id),
                    details={
                        "approval_id": str(approval.id),
                        "expired_at": expires_dt.isoformat(),
                    },
                )
                session.commit()
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail=f"Approval '{approval_id}' has expired and was cancelled.",
                )

        decided_at = utc_now()
        new_status = ApprovalStatus(payload.decision)
        update_res = session.execute(
            update(Approval)
            .where(
                Approval.id == approval.id,
                Approval.tenant_id == principal.tenant_id,
                Approval.status == ApprovalStatus.PENDING,
            )
            .values(
                status=new_status,
                reviewed_by=principal.username,
                reviewer_comment=payload.reviewer_comment,
                reviewed_at=decided_at,
            )
        )
        if update_res.rowcount != 1:
            session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval '{approval_id}' was already decided concurrently.",
            )

        record_audit_event(
            session,
            tenant_id=principal.tenant_id,
            case_id=approval.case_id,
            actor_type=ActorType.HUMAN,
            actor_id=principal.username,
            action="APPROVAL_DECIDED",
            target_type="approval",
            target_id=str(approval.id),
            details={
                "approval_id": str(approval.id),
                "decision": payload.decision,
                "action_type": approval.action_type,
                "reviewer_role": principal.role.value,
                "reviewer_comment": payload.reviewer_comment,
            },
        )
        session.commit()
        session.expire(approval)
        session.refresh(approval)
        return ApprovalRead.model_validate(approval)

    @application.post(
        "/approvals/{approval_id}/execute",
        response_model=ExternalActionExecutionRead,
        tags=["integrations"],
    )
    def execute_approval_action(
        approval_id: UUID,
        principal: ApproverPrincipal,
        session: DbSession,
        payload: ExternalActionExecuteRequest | None = None,
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> ExternalActionExecutionRead:
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Idempotency-Key header is required for external action execution.",
            )

        timeout_seconds = payload.timeout_seconds if payload else 5.0
        try:
            outcome = execute_approved_action(
                session,
                tenant_id=principal.tenant_id,
                approval_id=approval_id,
                actor_username=principal.username,
                actor_role=principal.role,
                idempotency_key=idempotency_key,
                timeout_seconds=timeout_seconds,
                adapter_registry=application.state.adapter_registry,
            )
        except ActionForbiddenError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except ActionNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ActionConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except ActionValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        record = ExternalActionExecutionRead.model_validate(outcome.execution)
        return record.model_copy(update={"deduplicated": outcome.deduplicated})

    @application.get(
        "/cases/{case_id}/executions",
        response_model=list[ExternalActionExecutionRead],
        tags=["integrations"],
    )
    def get_case_executions(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> list[ExternalActionExecutionRead]:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        executions = list_case_executions(
            session, tenant_id=principal.tenant_id, case_id=case.id
        )
        return [ExternalActionExecutionRead.model_validate(e) for e in executions]

    def _run_case_verification(
        case_id: str,
        principal: AuthenticatedPrincipal,
        session: Session,
        verifier,
    ) -> VerificationFindingResponse:
        case = _resolve_case(
            session, case_id, tenant_id=principal.tenant_id, actor_id=principal.username
        )
        return verifier(session, case)

    @application.get(
        "/cases/{case_id}/verification/order",
        response_model=VerificationFindingResponse,
        tags=["verification"],
    )
    def verify_case_order_endpoint(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> VerificationFindingResponse:
        return _run_case_verification(case_id, principal, session, verify_order_record)

    @application.get(
        "/cases/{case_id}/verification/refund",
        response_model=VerificationFindingResponse,
        tags=["verification"],
    )
    def verify_case_refund_endpoint(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> VerificationFindingResponse:
        return _run_case_verification(case_id, principal, session, verify_refund_status)

    @application.get(
        "/cases/{case_id}/verification/installation",
        response_model=VerificationFindingResponse,
        tags=["verification"],
    )
    def verify_case_installation_endpoint(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> VerificationFindingResponse:
        return _run_case_verification(case_id, principal, session, verify_installation_history)

    @application.get(
        "/cases/{case_id}/verification/service-history",
        response_model=VerificationFindingResponse,
        tags=["verification"],
    )
    def verify_case_service_history_endpoint(
        case_id: str,
        principal: CurrentPrincipal,
        session: DbSession,
    ) -> VerificationFindingResponse:
        return _run_case_verification(case_id, principal, session, verify_service_history)

    return application


def get_default_tenant_id(session: Session) -> UUID | None:
    """Return default tenant UUID if present in database."""
    return session.scalar(select(Tenant.id).where(Tenant.slug == "default"))


app = create_app()
