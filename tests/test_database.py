"""Tests for database initialization, Alembic migrations, and session persistence."""

from sqlalchemy import inspect, select

from queuemind.db.models import Case, Customer
from queuemind.db.session import create_db_engine, create_session_factory, init_db
from scripts.init_db import initialize_database
from scripts.seed import seed_database


def test_init_db_creates_all_tables(db_url: str) -> None:
    engine = create_db_engine(database_url=db_url)
    init_db(engine)

    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    expected_tables = {
        "customers",
        "customer_identities",
        "complaint_messages",
        "cases",
        "case_messages",
        "risk_assessments",
        "approvals",
        "audit_logs",
    }
    assert expected_tables.issubset(table_names)
    engine.dispose()


def test_alembic_migrations_apply_and_persist_across_sessions(tmp_path) -> None:
    db_file = tmp_path / "migrated.db"
    url = f"sqlite:///{db_file}"

    initialize_database(database_url=url)

    engine = create_db_engine(database_url=url)
    inspector = inspect(engine)
    assert "alembic_version" in set(inspector.get_table_names())
    assert "cases" in set(inspector.get_table_names())

    factory = create_session_factory(engine)
    with factory() as session1:
        seed_database(session1)

    # Close and reopen a brand-new session to verify persistence
    with factory() as session2:
        cases = session2.scalars(select(Case)).all()
        customers = session2.scalars(select(Customer)).all()
        assert len(cases) == 7
        assert len(customers) == 7

    engine.dispose()
