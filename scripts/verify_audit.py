"""CLI command to verify tamper-evident AuditLog hash chain integrity.

Usage:
    python -m scripts.verify_audit
"""

import sys
from uuid import UUID

from queuemind.audit import verify_audit_chain
from queuemind.db.session import get_session_factory


def main() -> None:
    tenant_arg: UUID | None = None
    if len(sys.argv) > 1:
        tenant_arg = UUID(sys.argv[1])

    factory = get_session_factory()
    with factory() as session:
        result = verify_audit_chain(session, tenant_id=tenant_arg)

    if result.valid:
        print(f"AUDIT CHAIN VERIFIED: {result.checked_count} record(s) intact.")
        raise SystemExit(0)

    print(
        f"AUDIT CHAIN FAILURE ({len(result.errors)} error(s) across {result.checked_count} rows):"
    )
    for err in result.errors:
        print(f"  - {err}")
    raise SystemExit(1)


if __name__ == "__main__":
    main()
