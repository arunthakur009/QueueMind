"""User provisioning helpers scoped to tenants."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.audit import record_audit_event
from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import Tenant, User
from queuemind.enums import ActorType, UserRole
from queuemind.security.passwords import hash_password


class UserAlreadyExistsError(ValueError):
    """Raised when attempting to register a duplicate username within a tenant."""


def create_user(
    session: Session,
    *,
    username: str,
    display_name: str,
    password: str,
    role: UserRole = UserRole.SUPPORT_AGENT,
    tenant_id: UUID = DEFAULT_TENANT_ID,
    actor_id: str = "system.bootstrap",
) -> User:
    """Create a tenant-scoped User with a PBKDF2-HMAC-SHA256 password hash."""
    clean_username = username.strip()
    existing = session.scalar(
        select(User).where(User.tenant_id == tenant_id, User.username == clean_username)
    )
    if existing is not None:
        raise UserAlreadyExistsError(
            f"User '{clean_username}' already exists in tenant '{tenant_id}'."
        )

    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise ValueError(f"Tenant '{tenant_id}' does not exist.")

    user = User(
        tenant_id=tenant_id,
        username=clean_username,
        display_name=display_name.strip(),
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    session.add(user)
    session.flush()
    record_audit_event(
        session,
        tenant_id=tenant_id,
        actor_type=ActorType.SYSTEM,
        actor_id=actor_id,
        action="USER_CREATED",
        target_type="user",
        target_id=str(user.id),
        details={"username": clean_username, "role": role.value},
    )
    session.commit()
    session.refresh(user)
    return user
