"""Real PostgreSQL 16 persistence, migration, concurrency, and rollback integration tests."""

import os
import shutil
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from queuemind.audit import verify_audit_chain
from queuemind.config import get_settings
from queuemind.db.models import Case, Tenant
from queuemind.db.session import (
    DEFAULT_TENANT_ID,
    create_db_engine,
    create_session_factory,
    reset_engine_cache,
)
from queuemind.intelligence.assessment_service import assess_all_cases
from scripts.seed import seed_database

PG_BIN_DIR = Path("/usr/lib/postgresql/16/bin")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def pg_dsn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Spin up an ephemeral local PostgreSQL 16 instance for integration verification."""
    initdb_bin = PG_BIN_DIR / "initdb"
    pg_ctl_bin = PG_BIN_DIR / "pg_ctl"
    if not initdb_bin.exists() or not pg_ctl_bin.exists():
        pytest.skip("PostgreSQL 16 binaries not installed on host.")

    data_dir = tmp_path / "pgdata"
    sock_dir = tmp_path / "pgsock"
    log_file = tmp_path / "pg.log"
    sock_dir.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [
            str(initdb_bin),
            "-D",
            str(data_dir),
            "-U",
            "postgres",
            "-A",
            "trust",
            "--encoding=UTF8",
        ],
        check=True,
        capture_output=True,
    )

    port = _free_port()
    subprocess.run(
        [
            str(pg_ctl_bin),
            "-D",
            str(data_dir),
            "-l",
            str(log_file),
            "-o",
            f"-p {port} -k {sock_dir}",
            "start",
        ],
        check=True,
        capture_output=True,
    )

    dsn = f"postgresql+psycopg://postgres@127.0.0.1:{port}/postgres"
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", dsn)
    get_settings.cache_clear()
    reset_engine_cache()

    try:
        yield dsn
    finally:
        reset_engine_cache()
        get_settings.cache_clear()
        subprocess.run(
            [str(pg_ctl_bin), "-D", str(data_dir), "stop", "-m", "immediate"],
            check=False,
            capture_output=True,
        )
        shutil.rmtree(data_dir, ignore_errors=True)


def test_postgres_migrations_seed_concurrency_and_rollback(pg_dsn: str) -> None:
    env = {**os.environ, "QUEUEMIND_DATABASE_URL": pg_dsn}

    # 1. Clean Alembic migration up -> down -> up
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env=env,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        check=True,
        env=env,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=True,
        env=env,
    )

    engine = create_db_engine(pg_dsn)
    factory = create_session_factory(engine)
    try:
        # Verify pooling and statement_timeout active on PostgreSQL
        with factory() as s:
            timeout_val = s.execute(text("SHOW statement_timeout")).scalar_one()
            assert timeout_val != "0"

            first_seed = seed_database(s)
            assert first_seed.cases_inserted == 7
            assert first_seed.messages_inserted == 8

            second_seed = seed_database(s)
            assert second_seed.cases_inserted == 0
            assert second_seed.messages_inserted == 0

            assessments = assess_all_cases(s)
            assert len(assessments) == 7

            audit_res = verify_audit_chain(s, tenant_id=DEFAULT_TENANT_ID)
            assert audit_res.valid is True
            assert audit_res.checked_count >= 14

        # 2. Transaction rollback test
        with factory() as s:
            rogue_slug = f"rollback-{uuid4().hex[:8]}"
            s.add(Tenant(slug=rogue_slug, name="Rollback Test"))
            s.flush()
            s.rollback()
        with factory() as s:
            assert s.scalar(select(Tenant).where(Tenant.slug == rogue_slug)) is None

        # 3. Concurrent session pooling check
        def _query_case(idx: int) -> str:
            with factory() as worker_session:
                case = worker_session.scalar(
                    select(Case).where(Case.case_reference == f"CASE-000{(idx % 7) + 1}")
                )
                assert case is not None
                return case.case_reference

        with ThreadPoolExecutor(max_workers=6) as pool:
            refs = list(pool.map(_query_case, range(12)))
        assert len(refs) == 12
    finally:
        engine.dispose()


def test_postgres_seed_demo_users_idempotent_and_prod_blocked(pg_dsn: str) -> None:
    """Verify scripts.seed_demo_users executes cleanly against PostgreSQL and blocks production."""
    base_env = {**os.environ, "DATABASE_URL": pg_dsn}
    base_env.pop("QUEUEMIND_DATABASE_URL", None)

    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=base_env)
    subprocess.run([sys.executable, "-m", "scripts.seed"], check=True, env=base_env)

    prod_res = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo_users"],
        capture_output=True,
        text=True,
        env={**base_env, "QUEUEMIND_ENV": "production", "QUEUEMIND_ENABLE_DEMO_USERS": "true"},
    )
    assert prod_res.returncode == 1
    assert "QUEUEMIND_ENV=production" in prod_res.stderr

    demo_env = {**base_env, "QUEUEMIND_ENV": "demo", "QUEUEMIND_ENABLE_DEMO_USERS": "true"}
    first = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo_users"],
        check=True,
        capture_output=True,
        text=True,
        env=demo_env,
    )
    assert "created=5, existing=0" in first.stdout

    second = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo_users"],
        check=True,
        capture_output=True,
        text=True,
        env=demo_env,
    )
    assert "created=0, existing=5" in second.stdout


def test_postgres_concurrent_ingestion_and_case_allocation(pg_dsn: str) -> None:
    """Verify PostgreSQL handles concurrent duplicate webhooks and distinct new cases cleanly."""
    from datetime import UTC, datetime
    from threading import Barrier

    from queuemind.db.models import ComplaintMessage
    from queuemind.enums import Channel
    from queuemind.ingestion import ingest_complaint_message
    from queuemind.schemas.complaint import ComplaintMessageCreate

    base_env = {**os.environ, "DATABASE_URL": pg_dsn}
    base_env.pop("QUEUEMIND_DATABASE_URL", None)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=base_env)

    engine = create_db_engine(database_url=pg_dsn)
    factory = create_session_factory(engine)
    try:
        with factory() as seed_session:
            seed_database(seed_session)

        barrier_dup = Barrier(2)

        def _ingest_duplicate(worker: int) -> tuple[bool, str]:
            with factory() as ws:
                barrier_dup.wait(timeout=5)
                res = ingest_complaint_message(
                    ws,
                    tenant_id=DEFAULT_TENANT_ID,
                    payload=ComplaintMessageCreate(
                        channel=Channel.EMAIL,
                        external_message_id="pg-concurrent-webhook-001",
                        sender_name="PG Race Customer",
                        sender_identifier="pgrace@example.com",
                        raw_text="My mixer stopped working completely.",
                        received_at=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
                        metadata={
                            "customer_email": "pgrace@example.com",
                            "identity_verified": True,
                        },
                    ),
                )
                return res.idempotent_replay, res.case.case_reference

        with ThreadPoolExecutor(max_workers=2) as pool:
            dup_outcomes = list(pool.map(_ingest_duplicate, [1, 2]))

        assert sorted(r[0] for r in dup_outcomes) == [False, True]
        assert dup_outcomes[0][1] == dup_outcomes[1][1]

        barrier_cases = Barrier(2)

        def _ingest_distinct(worker: int) -> str:
            with factory() as ws:
                barrier_cases.wait(timeout=5)
                res = ingest_complaint_message(
                    ws,
                    tenant_id=DEFAULT_TENANT_ID,
                    payload=ComplaintMessageCreate(
                        channel=Channel.EMAIL,
                        external_message_id=f"pg-distinct-{worker}",
                        sender_name=f"Distinct User {worker}",
                        sender_identifier=f"distinct{worker}@example.com",
                        raw_text=f"My heater issue worker {worker}.",
                        received_at=datetime(2026, 4, 15, 10, 5, tzinfo=UTC),
                        metadata={
                            "customer_email": f"distinct{worker}@example.com",
                            "identity_verified": True,
                        },
                    ),
                )
                return res.case.case_reference

        with ThreadPoolExecutor(max_workers=2) as pool:
            distinct_refs = list(pool.map(_ingest_distinct, [1, 2]))

        assert len(set(distinct_refs)) == 2
        with factory() as check_sess:
            persisted = check_sess.scalars(
                select(ComplaintMessage).where(
                    ComplaintMessage.external_message_id == "pg-concurrent-webhook-001"
                )
            ).all()
            assert len(persisted) == 1
    finally:
        engine.dispose()


def test_postgres_concurrent_multichannel_intake(
    pg_dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify PostgreSQL handles concurrent duplicate WebChat & Email intake webhooks."""
    import hashlib
    import hmac
    import json
    from threading import Barrier

    from queuemind.config import get_settings
    from queuemind.db.models import ComplaintMessage, InboundWebhookEvent
    from queuemind.intake import (
        InboundEmailAdapter,
        WebChatIntakeAdapter,
        process_normalized_messages,
    )
    from queuemind.intake.webchat import WebChatSessionRequest

    email_secret = "pg-email-secret-0123456789abcdef"
    monkeypatch.setenv("QUEUEMIND_WEBCHAT_SIGNING_SECRET", "pg-wc-signing-secret-0123456789abcdef")
    monkeypatch.setenv("QUEUEMIND_EMAIL_WEBHOOK_SECRET", email_secret)
    monkeypatch.setenv(
        "QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP",
        json.dumps({"support@pg.test": "default"}),
    )
    get_settings.cache_clear()
    settings = get_settings()

    base_env = {**os.environ, "DATABASE_URL": pg_dsn}
    base_env.pop("QUEUEMIND_DATABASE_URL", None)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=base_env)

    engine = create_db_engine(database_url=pg_dsn)
    factory = create_session_factory(engine)
    try:
        with factory() as seed_session:
            seed_database(seed_session)
            wc_adapter = WebChatIntakeAdapter()
            chat_token, _, conv_id, _, _ = wc_adapter.create_session_token(
                seed_session, settings=settings, req=WebChatSessionRequest()
            )

        wc_body = json.dumps(
            {
                "client_message_id": "pg-wc-dup-1",
                "sender_name": "PG WebChat User",
                "message_text": "My geyser is sparking!",
            }
        ).encode("utf-8")
        barrier_wc = Barrier(2)

        def _submit_wc(_worker: int) -> tuple[bool, str]:
            with factory() as ws:
                barrier_wc.wait(timeout=5)
                msg = WebChatIntakeAdapter().normalize_message(
                    ws, settings=settings, raw_body=wc_body, chat_token=chat_token
                )
                outcomes = process_normalized_messages(
                    ws, messages=[msg], signature_verified=True
                )
                return outcomes[0].idempotent_replay, outcomes[0].case_reference

        with ThreadPoolExecutor(max_workers=2) as pool:
            wc_outcomes = list(pool.map(_submit_wc, [1, 2]))
        assert sorted(r[0] for r in wc_outcomes) == [False, True]
        assert wc_outcomes[0][1] == wc_outcomes[1][1]

        em_body = json.dumps(
            {
                "event_id": "pg-email-dup-1",
                "message_id": "<pg-dup-1@example.com>",
                "from_email": "pgbuyer@example.com",
                "to_email": "support@pg.test",
                "body_text": "Order #99220 not delivered yet.",
                "received_at": "2026-04-17T10:00:00Z",
                "auth_results": {
                    "spf": "pass",
                    "dkim": "pass",
                    "dmarc": "pass",
                    "dkim_domain": "example.com",
                },
            }
        ).encode("utf-8")
        sig = (
            "sha256="
            + hmac.new(email_secret.encode("utf-8"), em_body, hashlib.sha256).hexdigest()
        )
        barrier_em = Barrier(2)

        def _submit_em(_worker: int) -> tuple[bool, str]:
            with factory() as ws:
                barrier_em.wait(timeout=5)
                msgs = InboundEmailAdapter().authenticate_and_parse(
                    ws, settings=settings, raw_body=em_body, signature_header=sig
                )
                outcomes = process_normalized_messages(
                    ws, messages=msgs, signature_verified=True
                )
                return outcomes[0].idempotent_replay, outcomes[0].case_reference

        with ThreadPoolExecutor(max_workers=2) as pool:
            em_outcomes = list(pool.map(_submit_em, [1, 2]))
        assert sorted(r[0] for r in em_outcomes) == [False, True]
        assert em_outcomes[0][1] == em_outcomes[1][1]

        with factory() as check_sess:
            assert (
                len(
                    check_sess.scalars(
                        select(InboundWebhookEvent).where(
                            InboundWebhookEvent.external_event_id == f"wc:{conv_id}:pg-wc-dup-1"
                        )
                    ).all()
                )
                == 1
            )
            assert (
                len(
                    check_sess.scalars(
                        select(ComplaintMessage).where(
                            ComplaintMessage.external_message_id == "<pg-dup-1@example.com>"
                        )
                    ).all()
                )
                == 1
            )
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_postgres_concurrent_response_draft_delivery_and_locking(
    pg_dsn: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PostgreSQL migration e2f3a4b5c6d7, draft locking, and concurrent delivery safety."""
    from threading import Barrier

    from queuemind.enums import UserRole
    from queuemind.responses import (
        DraftConflictError,
        create_response_draft,
        decide_response_draft,
        deliver_response_draft,
    )
    from queuemind.schemas.responses import StructuredResponseDraftCreate
    from queuemind.security.users import create_user

    monkeypatch.setenv("QUEUEMIND_ENV", "development")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", pg_dsn)
    get_settings.cache_clear()

    repo_root = Path(__file__).resolve().parents[2]
    alembic_bin = Path(sys.executable).parent / "alembic"
    env = os.environ.copy()
    env["QUEUEMIND_DATABASE_URL"] = pg_dsn
    env["QUEUEMIND_ENV"] = "development"
    subprocess.run(
        [str(alembic_bin), "upgrade", "head"],
        cwd=repo_root,
        env=env,
        check=True,
    )

    engine = create_db_engine(pg_dsn)
    factory = create_session_factory(engine)
    try:
        with factory() as s:
            seed_database(s)
            assess_all_cases(s)
            agent_u = create_user(
                s,
                username="pg-draft-agent",
                display_name="PG Agent",
                password="Password123!",
                role=UserRole.SUPPORT_AGENT,
            )
            mgr_u = create_user(
                s,
                username="pg-draft-mgr",
                display_name="PG Manager",
                password="Password123!",
                role=UserRole.SUPPORT_MANAGER,
            )
            draft = create_response_draft(
                s,
                tenant_id=DEFAULT_TENANT_ID,
                case_ref_or_id="CASE-0001",
                payload=StructuredResponseDraftCreate(
                    language="en",
                    intent_summary="Delivery status update for #45891",
                    response_type="STATUS_UPDATE",
                    response_text=(
                        "Thank you for checking on order #45891. "
                        "A support team member is reviewing delivery status."
                    ),
                ),
                created_by_username=agent_u.username,
                created_by_user_id=agent_u.id,
            )
            decide_response_draft(
                s,
                tenant_id=DEFAULT_TENANT_ID,
                case_ref_or_id="CASE-0001",
                draft_id=draft.draft_id,
                decision="APPROVED",
                comment="PG test approval",
                actor_username=mgr_u.username,
                actor_user_id=mgr_u.id,
                actor_role=mgr_u.role,
            )

        # Two concurrent workers trying to deliver the SAME draft with DIFFERENT idempotency keys:
        # Row-level FOR UPDATE guarantees 1 succeeds (SENT) and 1 gets 409 Conflict!
        barrier = Barrier(2)

        def _race_deliver(worker_idx: int) -> str:
            with factory() as ws:
                barrier.wait(timeout=5)
                try:
                    res = deliver_response_draft(
                        ws,
                        tenant_id=DEFAULT_TENANT_ID,
                        case_ref_or_id="CASE-0001",
                        draft_id=draft.draft_id,
                        actor_username="pg-draft-mgr",
                        actor_role=UserRole.SUPPORT_MANAGER,
                        idempotency_key=f"pg-race-del-{worker_idx}",
                    )
                    return f"DELIVERED:{res.status.value}"
                except DraftConflictError:
                    return "CONFLICT"

        with ThreadPoolExecutor(max_workers=2) as pool:
            race_results = list(pool.map(_race_deliver, [1, 2]))

        assert sorted(race_results) == ["CONFLICT", "DELIVERED:DELIVERY_SUCCEEDED"]

        with factory() as verify_s:
            from queuemind.db.models import ResponseDeliveryAttempt

            attempts = verify_s.scalars(
                select(ResponseDeliveryAttempt).where(
                    ResponseDeliveryAttempt.draft_id == draft.draft_id
                )
            ).all()
            assert len(attempts) == 1
            assert attempts[0].is_simulated is True
    finally:
        engine.dispose()
        get_settings.cache_clear()
