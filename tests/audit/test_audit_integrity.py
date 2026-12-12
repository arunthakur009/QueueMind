"""Tests for tamper-evident AuditLog hash chain and verification CLI."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from queuemind.audit import (
    AuditImmutabilityError,
    record_audit_event,
    verify_audit_chain,
)
from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import AuditLog
from queuemind.enums import ActorType
from scripts.seed import seed_database


def test_audit_chain_verifies_and_detects_tampering(
    db_session_factory: sessionmaker[Session],
) -> None:
    with db_session_factory() as s:
        seed_database(s)
        record_audit_event(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            actor_type=ActorType.HUMAN,
            actor_id="ops-1",
            action="TEST_EVENT_ONE",
            details={"step": 1},
        )
        record_audit_event(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            actor_type=ActorType.HUMAN,
            actor_id="ops-1",
            action="TEST_EVENT_TWO",
            details={"step": 2, "api_key": "should-never-appear"},
        )
        s.commit()

        # Secret must be redacted inside AuditLog.details
        entries = s.scalars(
            select(AuditLog).order_by(AuditLog.sequence_number.asc())
        ).all()
        assert entries[-1].details["api_key"] == "[REDACTED]"

        res = verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID)
        assert res.valid is True
        assert res.checked_count >= 9

    # ORM-level mutation must raise AuditImmutabilityError
    with db_session_factory() as s:
        first = s.scalar(select(AuditLog).order_by(AuditLog.sequence_number.asc()).limit(1))
        assert first is not None
        first.action = "MODIFIED_VIA_ORM"
        with pytest.raises(AuditImmutabilityError):
            s.flush()
        s.rollback()

    # 1) Direct SQL modification detected
    with db_session_factory() as s:
        target = s.scalar(
            select(AuditLog).where(AuditLog.action == "TEST_EVENT_ONE")
        )
        assert target is not None
        s.execute(
            text("UPDATE audit_logs SET action = 'FORGED_ACTION' WHERE id = :id"),
            {"id": str(target.id).replace("-", "")},
        )
        # Fallback match if uuid is hyphenated in DB driver
        s.execute(
            text("UPDATE audit_logs SET action = 'FORGED_ACTION' WHERE action = 'TEST_EVENT_ONE'")
        )
        s.commit()
        s.expire_all()
        tampered = verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID)
        assert tampered.valid is False
        assert any("mismatch" in err.lower() for err in tampered.errors)

        # Restore action so we can isolate deletion & reordering checks cleanly
        s.execute(
            text("UPDATE audit_logs SET action = 'TEST_EVENT_ONE' WHERE action = 'FORGED_ACTION'")
        )
        s.commit()
        s.expire_all()
        assert verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID).valid is True

    # 2) Direct SQL reordering (swap sequence_number) detected
    with db_session_factory() as s:
        rows = s.scalars(
            select(AuditLog)
            .where(AuditLog.action.in_(["TEST_EVENT_ONE", "TEST_EVENT_TWO"]))
            .order_by(AuditLog.sequence_number.asc())
        ).all()
        assert len(rows) == 2
        seq1, seq2 = rows[0].sequence_number, rows[1].sequence_number
        s.execute(
            text("UPDATE audit_logs SET sequence_number = :s WHERE action = 'TEST_EVENT_ONE'"),
            {"s": seq2},
        )
        s.execute(
            text("UPDATE audit_logs SET sequence_number = :s WHERE action = 'TEST_EVENT_TWO'"),
            {"s": seq1},
        )
        s.commit()
        s.expire_all()
        reordered = verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID)
        assert reordered.valid is False

        # Restore sequence numbers
        s.execute(
            text("UPDATE audit_logs SET sequence_number = :s WHERE action = 'TEST_EVENT_ONE'"),
            {"s": seq1},
        )
        s.execute(
            text("UPDATE audit_logs SET sequence_number = :s WHERE action = 'TEST_EVENT_TWO'"),
            {"s": seq2},
        )
        s.commit()
        s.expire_all()
        assert verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID).valid is True

    # 3) Direct SQL deletion of middle record detected
    with db_session_factory() as s:
        s.execute(text("DELETE FROM audit_logs WHERE action = 'TEST_EVENT_ONE'"))
        s.commit()
        s.expire_all()
        deleted = verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID)
        assert deleted.valid is False
        assert any("gap" in err.lower() or "prev_hash" in err.lower() for err in deleted.errors)


def test_verify_audit_cli_command(tmp_path: Path) -> None:
    db_file = tmp_path / "audit_cli.db"
    env = {
        **os.environ,
        "QUEUEMIND_DATABASE_URL": f"sqlite:///{db_file}",
    }
    subprocess.run([sys.executable, "-m", "scripts.init_db"], check=True, env=env)
    subprocess.run([sys.executable, "-m", "scripts.seed"], check=True, env=env)
    verify = subprocess.run(
        [sys.executable, "-m", "scripts.verify_audit"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert verify.returncode == 0
    assert "AUDIT CHAIN VERIFIED" in verify.stdout
