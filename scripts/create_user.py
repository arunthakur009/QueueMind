"""CLI utility to provision a QueueMind user with an RBAC role.

Usage:
    python -m scripts.create_user --username ops1 --display-name "Ops Lead" --role ops_lead
"""

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from queuemind.db.models import Tenant
from queuemind.db.session import ensure_default_tenant, get_session_factory, init_db
from queuemind.enums import UserRole
from queuemind.security.users import UserAlreadyExistsError, create_user


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision a tenant-scoped QueueMind user.")
    parser.add_argument("--username", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument(
        "--role",
        choices=[r.value for r in UserRole],
        default=UserRole.SUPPORT_AGENT.value,
    )
    parser.add_argument("--tenant-slug", default="default")
    parser.add_argument(
        "--password-env",
        default=None,
        help="Optional environment variable name holding the password (avoids shell history).",
    )
    args = parser.parse_args()

    password = os.environ.get(args.password_env) if args.password_env else None
    if not password:
        password = getpass.getpass("Password (min 8 chars): ")
    if len(password) < 8:
        print("Error: password must be at least 8 characters.", file=sys.stderr)
        return 1

    init_db()
    session_factory = get_session_factory()
    with session_factory() as session:
        if args.tenant_slug == "default":
            tenant = ensure_default_tenant(session)
        else:
            tenant = session.scalar(select(Tenant).where(Tenant.slug == args.tenant_slug))
            if tenant is None:
                print(f"Error: tenant slug '{args.tenant_slug}' not found.", file=sys.stderr)
                return 1
        try:
            user = create_user(
                session,
                username=args.username,
                display_name=args.display_name,
                password=password,
                role=UserRole(args.role),
                tenant_id=tenant.id,
                actor_id="cli.create_user",
            )
        except UserAlreadyExistsError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    print(
        f"Created user id={user.id} username={user.username} "
        f"role={user.role.value} tenant={tenant.slug}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
