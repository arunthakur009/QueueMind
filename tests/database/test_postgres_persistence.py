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
