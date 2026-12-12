"""FastAPI authentication and role-based authorization dependencies."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.audit import record_audit_event
from queuemind.db.models import Tenant, User
from queuemind.db.session import get_db
from queuemind.enums import ActorType, UserRole
from queuemind.security.tokens import TokenValidationError, decode_access_token

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Server-verified identity, tenant, and role bound to the current request."""

    user_id: UUID
    tenant_id: UUID
    tenant_slug: str
    username: str
    display_name: str
    role: UserRole


def get_current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[Session, Depends(get_db)],
) -> AuthenticatedPrincipal:
    """Authenticate Bearer JWT token and verify active user + tenant in DB."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = decode_access_token(credentials.credentials)
    except TokenValidationError as exc:
        record_audit_event(
            session,
            action="AUTH_TOKEN_REJECTED",
            actor_type=ActorType.SYSTEM,
            actor_id="security.auth",
            details={
                "reason": str(exc),
                "path": request.url.path,
                "correlation_id": getattr(request.state, "correlation_id", None),
            },
        )
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = session.scalar(
        select(User).where(
            User.id == claims.user_id,
            User.tenant_id == claims.tenant_id,
            User.is_active.is_(True),
        )
    )
    tenant = session.scalar(
        select(Tenant).where(Tenant.id == claims.tenant_id, Tenant.is_active.is_(True))
    )
    if user is None or tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User or tenant is inactive or no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    principal = AuthenticatedPrincipal(
        user_id=user.id,
        tenant_id=tenant.id,
        tenant_slug=tenant.slug,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
    )
    request.state.principal = principal
    return principal


def require_roles(*allowed_roles: UserRole) -> Callable[..., AuthenticatedPrincipal]:
    """Enforce that the authenticated principal holds one of the allowed RBAC roles."""
    allowed = frozenset(allowed_roles)

    def _dependency(
        request: Request,
        principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
        session: Annotated[Session, Depends(get_db)],
    ) -> AuthenticatedPrincipal:
        if principal.role not in allowed:
            record_audit_event(
                session,
                tenant_id=principal.tenant_id,
                action="AUTH_FORBIDDEN",
                actor_type=ActorType.HUMAN,
                actor_id=principal.username,
                details={
                    "role": principal.role.value,
                    "required_roles": sorted(r.value for r in allowed),
                    "path": request.url.path,
                    "correlation_id": getattr(request.state, "correlation_id", None),
                },
            )
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this operation.",
            )
        return principal

    return _dependency
