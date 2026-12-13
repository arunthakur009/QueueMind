"""Idempotent CLI provisioner for public non-production hackathon demo accounts.

Usage:
    QUEUEMIND_ENV=demo QUEUEMIND_ENABLE_DEMO_USERS=true \\
        python -m scripts.seed_demo_users

Warning:
    These credentials are intentionally public for hackathon evaluators and
    must ONLY be provisioned against an isolated synthetic-data deployment.
    Provisioning is disabled by default and strictly forbidden in production.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from queuemind.config import Settings, get_settings
from queuemind.db.base import DEFAULT_TENANT_SLUG
from queuemind.db.models import Tenant, User
from queuemind.db.session import get_session_factory
from queuemind.enums import UserRole
from queuemind.security.users import UserAlreadyExistsError, create_user

# Public non-production demo password intentionally documented for hackathon evaluators.
PUBLIC_DEMO_USER_PASSWORD = "QueueMindDemo2026!"


@dataclass(frozen=True)
class DemoUserSpec:
    """Definition of one public hackathon demo operator account."""

    username: str
    display_name: str
    role: UserRole


DEMO_USER_SPECS: tuple[DemoUserSpec, ...] = (
    DemoUserSpec(
        username="demo-admin",
        display_name="Demo Operations Admin",
        role=UserRole.ADMIN,
    ),
    DemoUserSpec(
        username="demo-ops",
        display_name="Demo Operations Lead",
        role=UserRole.OPS_LEAD,
    ),
    DemoUserSpec(
        username="demo-manager",
        display_name="Demo Support Manager",
        role=UserRole.SUPPORT_MANAGER,
    ),
    DemoUserSpec(
        username="demo-agent",
        display_name="Demo Support Agent",
        role=UserRole.SUPPORT_AGENT,
    ),
    DemoUserSpec(
        username="demo-agent-2",
        display_name="Demo Support Agent 2",
        role=UserRole.SUPPORT_AGENT,
    ),
)


class DemoProvisioningError(RuntimeError):
    """Base error for demo account provisioning guardrails."""


class DemoUsersDisabledError(DemoProvisioningError):
    """Raised when QUEUEMIND_ENABLE_DEMO_USERS is not enabled."""


class DemoUsersForbiddenInProductionError(DemoProvisioningError):
    """Raised when demo provisioning is attempted while QUEUEMIND_ENV=production."""


@dataclass(frozen=True)
class DemoUserProvisionResult:
    """Outcome for one demo user processed by seed_demo_users."""

    username: str
    role: UserRole
    status: str  # "created" | "existing"
    tenant_slug: str
    user_id: UUID


@dataclass(frozen=True)
class DemoSeedSummary:
    """Aggregated outcome report for a seed_demo_users run."""

    tenant_slug: str
    tenant_id: UUID
    results: tuple[DemoUserProvisionResult, ...]

    @property
    def created_count(self) -> int:
        return sum(1 for item in self.results if item.status == "created")

    @property
    def existing_count(self) -> int:
        return sum(1 for item in self.results if item.status == "existing")


def assert_demo_provisioning_allowed(settings: Settings | None = None) -> Settings:
    """Enforce production rejection and explicit opt-in gating before seeding users."""
    resolved = settings if settings is not None else get_settings()
    if resolved.env == "production":
        raise DemoUsersForbiddenInProductionError(
            "Refusing to provision public demo users because QUEUEMIND_ENV=production."
        )
    if not resolved.enable_demo_users:
        raise DemoUsersDisabledError(
            "Demo user provisioning is disabled by default. "
            "Set QUEUEMIND_ENABLE_DEMO_USERS=true in a non-production/demo deployment to proceed."
        )
    return resolved


def seed_demo_users(
    session: Session,
    *,
    tenant_slug: str = DEFAULT_TENANT_SLUG,
    password: str = PUBLIC_DEMO_USER_PASSWORD,
    settings: Settings | None = None,
    specs: Sequence[DemoUserSpec] = DEMO_USER_SPECS,
    actor_id: str = "cli.seed_demo_users",
) -> DemoSeedSummary:
    """Idempotently provision public hackathon demo users into an existing tenant.

    Never overwrites existing users' passwords, roles, display names, or active status.
    """
    assert_demo_provisioning_allowed(settings)

    clean_slug = tenant_slug.strip() or DEFAULT_TENANT_SLUG
    tenant = session.scalar(select(Tenant).where(Tenant.slug == clean_slug))
    if tenant is None:
        raise DemoProvisioningError(
            f"Demo tenant '{clean_slug}' does not exist. "
            "Run database migrations and 'python -m scripts.seed' first."
        )
    if not tenant.is_active:
        raise DemoProvisioningError(f"Tenant '{clean_slug}' is inactive.")

    outcomes: list[DemoUserProvisionResult] = []
    for spec in specs:
        existing = session.scalar(
            select(User).where(
                User.tenant_id == tenant.id,
                User.username == spec.username,
            )
        )
        if existing is not None:
            outcomes.append(
                DemoUserProvisionResult(
                    username=existing.username,
                    role=existing.role,
                    status="existing",
                    tenant_slug=tenant.slug,
                    user_id=existing.id,
                )
            )
            continue

        try:
            created = create_user(
                session,
                username=spec.username,
                display_name=spec.display_name,
                password=password,
                role=spec.role,
                tenant_id=tenant.id,
                actor_id=actor_id,
            )
            outcomes.append(
                DemoUserProvisionResult(
                    username=created.username,
                    role=created.role,
                    status="created",
                    tenant_slug=tenant.slug,
                    user_id=created.id,
                )
            )
        except UserAlreadyExistsError:
            session.rollback()
            raced = session.scalar(
                select(User).where(
                    User.tenant_id == tenant.id,
                    User.username == spec.username,
                )
            )
            if raced is None:
                raise
            outcomes.append(
                DemoUserProvisionResult(
                    username=raced.username,
                    role=raced.role,
                    status="existing",
                    tenant_slug=tenant.slug,
                    user_id=raced.id,
                )
            )

    return DemoSeedSummary(
        tenant_slug=tenant.slug,
        tenant_id=tenant.id,
        results=tuple(outcomes),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Idempotently provision public hackathon demo users "
            "(disabled by default; strictly forbidden in production)."
        )
    )
    parser.add_argument(
        "--tenant-slug",
        default=DEFAULT_TENANT_SLUG,
        help=f"Target existing tenant slug (default: {DEFAULT_TENANT_SLUG}).",
    )
    parser.add_argument(
        "--password-env",
        default=None,
        help="Optional env var overriding the default public hackathon password.",
    )
    args = parser.parse_args(argv)

    password = PUBLIC_DEMO_USER_PASSWORD
    if args.password_env:
        env_password = os.environ.get(args.password_env, "").strip()
        if not env_password:
            print(
                f"Error: environment variable '{args.password_env}' is unset or empty.",
                file=sys.stderr,
            )
            return 1
        password = env_password

    settings = get_settings()
    try:
        assert_demo_provisioning_allowed(settings)
        session_factory = get_session_factory()
        with session_factory() as session:
            summary = seed_demo_users(
                session,
                tenant_slug=args.tenant_slug,
                password=password,
                settings=settings,
            )
    except DemoProvisioningError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        print(f"Database error while provisioning demo users: {exc}", file=sys.stderr)
        return 1

    print(f"Demo user provisioning report (tenant={summary.tenant_slug}, env={settings.env}):")
    for item in summary.results:
        print(
            f"  - [{item.status}] {item.username} "
            f"(role={item.role.value}, id={item.user_id})"
        )
    print(
        f"Completed: created={summary.created_count}, existing={summary.existing_count}, "
        f"total={len(summary.results)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
