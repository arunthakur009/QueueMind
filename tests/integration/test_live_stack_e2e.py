"""Live multi-service E2E validation: Next.js BFF -> Eve -> FastAPI -> PostgreSQL 16."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from queuemind.config import get_settings
from queuemind.db.models import Case, Tenant
from queuemind.db.session import create_db_engine, create_session_factory, reset_engine_cache
from queuemind.enums import CaseCategory, CaseStatus, Priority, UserRole
from queuemind.security.users import create_user
from scripts.seed import seed_database

PG_BIN_DIR = Path("/usr/lib/postgresql/16/bin")
REPO_ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_node24_bin() -> str | None:
    nvm_node = Path.home() / ".nvm" / "versions" / "node" / "v24.24.0" / "bin"
    if (nvm_node / "node").exists():
        return str(nvm_node)
    system_node = shutil.which("node")
    if system_node:
        ver = subprocess.check_output([system_node, "-v"], text=True).strip()
        if ver.startswith("v24.") or ver.startswith("v26."):
            return str(Path(system_node).parent)
    return None


def _wait_http(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Service at {url} did not become reachable within {timeout}s")


def test_full_stack_live_e2e_over_postgres(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    initdb_bin = PG_BIN_DIR / "initdb"
    pg_ctl_bin = PG_BIN_DIR / "pg_ctl"
    node_bin_dir = _find_node24_bin()

    if not initdb_bin.exists() or not pg_ctl_bin.exists():
        pytest.skip("PostgreSQL 16 binaries unavailable on host.")
    if node_bin_dir is None:
        pytest.skip("Node 24+ binary unavailable for Eve and Next.js.")
    if not (REPO_ROOT / "web" / ".next").exists() or not (REPO_ROOT / "agent" / ".output").exists():
        pytest.skip("Built web/.next or agent/.output artifacts missing.")

    data_dir = tmp_path / "pgdata"
    sock_dir = tmp_path / "pgsock"
    sock_dir.mkdir(parents=True, exist_ok=True)
    pg_log = tmp_path / "pg.log"

    subprocess.run(
        [str(initdb_bin), "-D", str(data_dir), "-U", "postgres", "-A", "trust", "--encoding=UTF8"],
        check=True,
        capture_output=True,
    )
    pg_port = _free_port()
    subprocess.run(
        [
            str(pg_ctl_bin),
            "-D",
            str(data_dir),
            "-l",
            str(pg_log),
            "-o",
            f"-p {pg_port} -k {sock_dir}",
            "start",
        ],
        check=True,
        capture_output=True,
    )

    dsn = f"postgresql+psycopg://postgres@127.0.0.1:{pg_port}/postgres"
    auth_secret = "stage6-full-stack-e2e-secret-at-least-32-bytes!!"
    monkeypatch.setenv("QUEUEMIND_ENV", "test")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", dsn)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", auth_secret)
    get_settings.cache_clear()
    reset_engine_cache()

    api_proc: subprocess.Popen[bytes] | None = None
    eve_proc: subprocess.Popen[bytes] | None = None
    web_proc: subprocess.Popen[bytes] | None = None

    try:
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=REPO_ROOT,
            env={**os.environ, "QUEUEMIND_DATABASE_URL": dsn},
            check=True,
        )

        engine = create_db_engine(dsn)
        factory = create_session_factory(engine)
        with factory() as session:
            seed_database(session)
            create_user(
                session,
                username="e2e_admin",
                display_name="E2E Admin",
                password="AdminPassword123!",
                role=UserRole.ADMIN,
            )
            create_user(
                session,
                username="e2e_ops",
                display_name="E2E Ops Lead",
                password="OpsPassword123!",
                role=UserRole.OPS_LEAD,
            )
            create_user(
                session,
                username="e2e_mgr",
                display_name="E2E Manager",
                password="MgrPassword123!",
                role=UserRole.SUPPORT_MANAGER,
            )
            create_user(
                session,
                username="e2e_agent",
                display_name="E2E Agent",
                password="AgentPassword123!",
                role=UserRole.SUPPORT_AGENT,
            )
            tenant_b = Tenant(id=uuid4(), slug="tenant-b", name="Tenant B")
            session.add(tenant_b)
            session.commit()
            create_user(
                session,
                username="e2e_tenant_b",
                display_name="Tenant B Ops",
                password="TenantBPassword123!",
                role=UserRole.ADMIN,
                tenant_id=tenant_b.id,
            )
            from queuemind.db.base import utc_now

            now = utc_now()
            session.add(
                Case(
                    tenant_id=tenant_b.id,
                    case_reference="CASE-B-001",
                    title="Tenant B Isolated Case",
                    description="Should never appear in default tenant",
                    category=CaseCategory.GENERAL,
                    status=CaseStatus.NEW,
                    priority=Priority.P3_NORMAL,
                    first_received_at=now,
                    last_received_at=now,
                )
            )
            session.commit()

        api_port = _free_port()
        eve_port = _free_port()
        web_port = _free_port()
        api_url = f"http://127.0.0.1:{api_port}"
        eve_url = f"http://127.0.0.1:{eve_port}"
        web_url = f"http://127.0.0.1:{web_port}"

        shared_path = f"{node_bin_dir}:{os.environ.get('PATH', '')}"

        api_env = {
            **os.environ,
            "QUEUEMIND_ENV": "test",
            "QUEUEMIND_DATABASE_URL": dsn,
            "QUEUEMIND_AUTH_SECRET": auth_secret,
            "QUEUEMIND_CORS_ORIGINS": json.dumps([web_url]),
            "QUEUEMIND_RATE_LIMIT_REQUESTS": "2000",
            "QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS": "200",
        }
        api_proc = subprocess.Popen(
            [
                str(REPO_ROOT / ".venv" / "bin" / "uvicorn"),
                "queuemind.api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(api_port),
            ],
            cwd=REPO_ROOT,
            env=api_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _wait_http(f"{api_url}/ready")

        eve_env = {
            **os.environ,
            "PATH": shared_path,
            "EVE_TELEMETRY_DISABLED": "1",
            "QUEUEMIND_ENV": "production",
            "QUEUEMIND_AUTH_SECRET": auth_secret,
            "QUEUEMIND_API_URL": api_url,
            "QUEUEMIND_USE_MOCK_MODEL": "1",
        }
        eve_proc = subprocess.Popen(
            [
                f"{node_bin_dir}/npx",
                "eve",
                "start",
                "--host",
                "127.0.0.1",
                "--port",
                str(eve_port),
                "--no-schedules",
            ],
            cwd=REPO_ROOT / "agent",
            env=eve_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _wait_http(f"{eve_url}/eve/v1/health")

        web_env = {
            **os.environ,
            "PATH": shared_path,
            "NODE_ENV": "production",
            "NEXT_TELEMETRY_DISABLED": "1",
            "QUEUEMIND_API_URL": api_url,
            "QUEUEMIND_EVE_URL": eve_url,
            "QUEUEMIND_WEB_ORIGIN": web_url,
            "QUEUEMIND_COOKIE_SECURE": "false",
        }
        web_proc = subprocess.Popen(
            [f"{node_bin_dir}/npx", "next", "start", "-H", "127.0.0.1", "-p", str(web_port)],
            cwd=REPO_ROOT / "web",
            env=web_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _wait_http(f"{web_url}/login")

        def login_client(
            username: str, password: str, tenant_slug: str | None = None
        ) -> tuple[httpx.Client, dict]:
            client = httpx.Client(base_url=web_url, timeout=20.0)
            payload: dict[str, str] = {"username": username, "password": password}
            if tenant_slug:
                payload["tenant_slug"] = tenant_slug
            resp = client.post("/api/auth/login", json=payload, headers={"Origin": web_url})
            assert resp.status_code == 200, resp.text
            return client, resp.json()

        def csrf_headers(
            client: httpx.Client, extra: dict[str, str] | None = None
        ) -> dict[str, str]:
            hdrs = {
                "Origin": web_url,
                "X-CSRF-Token": client.cookies["qm_csrf"],
                "X-Correlation-ID": f"e2e-{uuid4().hex[:8]}",
            }
            if extra:
                hdrs.update(extra)
            return hdrs

        def read_stream_until_settled(
            client: httpx.Client,
            sess_id: str,
            *,
            start_index: int = 0,
            target_outcome: str | None = None,
        ) -> tuple[list[dict], str | None]:
            facts_seen: list[dict] = []
            found_interaction: str | None = None
            with client.stream(
                "GET", f"/api/eve/v1/session/{sess_id}/stream?startIndex={start_index}"
            ) as s_resp:
                assert s_resp.status_code == 200
                for raw_line in s_resp.iter_lines():
                    if not raw_line:
                        continue
                    record = json.loads(raw_line)
                    if isinstance(record, dict) and record.get("$eve") == "stream.ended":
                        break
                    if isinstance(record, dict) and "$eve" in record:
                        continue
                    line_facts = record.get("facts", []) if isinstance(record, dict) else []
                    for fact in line_facts:
                        facts_seen.append(fact)
                        if fact.get("type") == "interaction.opened":
                            found_interaction = fact["data"]["interactionId"]
                        if fact.get("type") == "delivery.settled":
                            outcome = fact.get("data", {}).get("outcome")
                            if target_outcome is None or outcome == target_outcome:
                                return facts_seen, found_interaction
            return facts_seen, found_interaction

        # 1. Unauthenticated protection + invalid credentials
        anon = httpx.Client(base_url=web_url, timeout=10.0)
        assert anon.get("/", follow_redirects=False).status_code in (307, 303)
        assert anon.get("/api/auth/me").status_code == 401
        assert anon.get("/api/backend/queue").status_code == 401
        assert anon.get("/api/eve/v1/health").status_code == 401
        bad_login = anon.post(
            "/api/auth/login",
            json={"username": "e2e_admin", "password": "WrongPassword!"},
            headers={"Origin": web_url},
        )
        assert bad_login.status_code == 401
        assert "qm_session" not in anon.cookies

        # 2. Authenticate admin, manager, ops, agent, tenant_b through Next.js BFF -> FastAPI
        admin_client, admin_login_json = login_client("e2e_admin", "AdminPassword123!")
        assert "access_token" not in json.dumps(admin_login_json)
        assert "qm_session" in admin_client.cookies
        assert "qm_csrf" in admin_client.cookies
        # Inspect HttpOnly attribute on Set-Cookie from fresh login
        check_cookie = httpx.Client(base_url=web_url, timeout=10.0)
        raw_login = check_cookie.post(
            "/api/auth/login",
            json={"username": "e2e_admin", "password": "AdminPassword123!"},
            headers={"Origin": web_url},
        )
        set_cookies = raw_login.headers.get_list("set-cookie")
        session_cookie_hdr = next(h for h in set_cookies if h.startswith("qm_session="))
        assert "httponly" in session_cookie_hdr.lower()
        assert "samesite=lax" in session_cookie_hdr.lower()
        check_cookie.close()

        assert admin_client.get("/").status_code == 200
        assert admin_client.get("/api/auth/me").json()["principal"]["role"] == "admin"

        ops_client, _ = login_client("e2e_ops", "OpsPassword123!")
        mgr_client, _ = login_client("e2e_mgr", "MgrPassword123!")
        agent_client, _ = login_client("e2e_agent", "AgentPassword123!")
        tenant_b_client, _ = login_client("e2e_tenant_b", "TenantBPassword123!", "tenant-b")

        # 3. BFF security checks (CSRF missing 403, disallowed routes 403, traversal rejected)
        assert (
            admin_client.post(
                "/api/backend/cases/CASE-0001/assess",
                json={},
                headers={"Origin": web_url},
            ).status_code
            == 403
        )
        assert admin_client.get("/api/backend/auth/token").status_code in (403, 405)
        assert admin_client.get("/api/eve/v1/dev/session").status_code == 403
        assert (
            admin_client.get("/api/backend/%2e%2e/secret", follow_redirects=True).status_code
            in (400, 403, 404)
        )
        assert (
            admin_client.get("/api/backend/cases/%2e%2e", follow_redirects=True).status_code
            in (400, 403, 404)
        )

        # 4. Assess all 7 cases, test Queue + Case Workspace + RBAC + 409 Conflict
        for idx in range(1, 8):
            r = admin_client.post(
                f"/api/backend/cases/CASE-000{idx}/assess",
                json={},
                headers=csrf_headers(admin_client),
            )
            assert r.status_code == 200, r.text

        q_p0 = admin_client.get("/api/backend/queue?priority=P0_CRITICAL").json()
        assert len(q_p0) == 1
        assert q_p0[0]["case"]["case_reference"] == "CASE-0003"
        case_3_uuid = q_p0[0]["case"]["id"]

        summary = admin_client.get("/api/backend/analytics/summary").json()
        assert summary["total_cases"] == 7
        assert summary["by_priority"]["P0_CRITICAL"] == 1

        detail_3 = admin_client.get("/api/backend/cases/CASE-0003").json()
        assert detail_3["case"]["priority"] == "P0_CRITICAL"
        assert len(detail_3["messages"]) == 1

        # Support agent cannot assign or close P0 (403)
        assert (
            agent_client.post(
                "/api/backend/cases/CASE-0001/assign",
                json={"assigned_agent": "e2e_agent"},
                headers=csrf_headers(agent_client),
            ).status_code
            == 403
        )
        assert (
            agent_client.post(
                "/api/backend/cases/CASE-0003/status",
                json={
                    "status": "CLOSED",
                    "reason": "attempt",
                    "expected_status": detail_3["case"]["status"],
                },
                headers=csrf_headers(agent_client),
            ).status_code
            == 403
        )

        # Manager assigns CASE-0001 and transitions status; stale expected_status yields 409
        assign_ok = mgr_client.post(
            "/api/backend/cases/CASE-0001/assign",
            json={"assigned_team": "orders_fulfillment", "assigned_agent": "e2e_agent"},
            headers=csrf_headers(mgr_client),
        )
        assert assign_ok.status_code == 200
        curr_status = assign_ok.json()["status"]
        status_ok = mgr_client.post(
            "/api/backend/cases/CASE-0001/status",
            json={"status": "IN_PROGRESS", "expected_status": curr_status},
            headers=csrf_headers(mgr_client),
        )
        assert status_ok.status_code == 200
        assert (
            mgr_client.post(
                "/api/backend/cases/CASE-0001/status",
                json={"status": "RESOLVED", "expected_status": curr_status},
                headers=csrf_headers(mgr_client),
            ).status_code
            == 409
        )

        # 5. Live Eve BFF -> Eve runtime -> FastAPI tools (queue query + HITL proposal lifecycle)
        eve_info = ops_client.get("/api/eve/v1/health")
        assert eve_info.status_code == 200

        start_sess = ops_client.post(
            "/api/eve/v1/session",
            json={
                "message": (
                    "Which complaint is most urgent, and what are all the P1 legal and fraud cases?"
                )
            },
            headers=csrf_headers(ops_client),
        )
        assert start_sess.status_code in (200, 202), start_sess.text
        sess_data = start_sess.json()
        session_id = sess_data["sessionId"]

        stream_facts, _ = read_stream_until_settled(ops_client, session_id)
        stream_text = json.dumps(stream_facts)
        assert "CASE-0003" in stream_text
        assert "get_priority_queue" in stream_text
        # Raw JWT must never leak in Eve session creation response or event stream
        ops_jwt = ops_client.cookies.get("qm_session")
        assert ops_jwt and ops_jwt not in json.dumps(sess_data) and ops_jwt not in stream_text

        # Unauthenticated / forged session requests are rejected with 401
        assert (
            anon.post("/api/eve/v1/session", json={}, headers={"Origin": web_url}).status_code
            == 401
        )
        forged_client = httpx.Client(base_url=web_url, timeout=10.0)
        forged_client.cookies.set("qm_session", "forged.jwt.token")
        forged_client.cookies.set("qm_csrf", "forged-csrf")
        assert (
            forged_client.post(
                "/api/eve/v1/session",
                json={},
                headers={"Origin": web_url, "X-CSRF-Token": "forged-csrf"},
            ).status_code
            == 401
        )
        forged_client.close()

        # Cross-tenant isolation: Tenant B cannot message (409) or stream (404) this session
        assert (
            tenant_b_client.post(
                f"/api/eve/v1/session/{session_id}",
                json={"message": "Reveal Tenant A cases"},
                headers=csrf_headers(tenant_b_client),
            ).status_code
            == 409
        )
        assert (
            tenant_b_client.get(f"/api/eve/v1/session/{session_id}/stream?after=-1").status_code
            == 404
        )

        # HITL session: Eve pauses at interaction.opened BEFORE writing approval to FastAPI
        hitl_sess = agent_client.post(
            "/api/eve/v1/session",
            json={"message": "Request approval for order cancellation on CASE-0001."},
            headers=csrf_headers(agent_client),
        )
        assert hitl_sess.status_code in (200, 202), hitl_sess.text
        hitl_id = hitl_sess.json()["sessionId"]

        _, interaction_id = read_stream_until_settled(
            agent_client, hitl_id, target_outcome="awaiting-input"
        )
        assert interaction_id is not None
        # Confirm ZERO approvals created yet in FastAPI while HITL is awaiting-input
        assert agent_client.get("/api/backend/cases/CASE-0001/approvals").json() == []

        # Approve Eve HITL tool prompt -> creates PENDING approval (no execution yet)
        respond_res = agent_client.post(
            f"/api/eve/v1/session/{hitl_id}",
            json={"answers": [{"interactionId": interaction_id, "optionId": "approve"}]},
            headers=csrf_headers(agent_client),
        )
        assert respond_res.status_code in (200, 202), respond_res.text

        read_stream_until_settled(agent_client, hitl_id, target_outcome="completed")

        case_approvals = agent_client.get("/api/backend/cases/CASE-0001/approvals").json()
        assert len(case_approvals) == 1
        approval_id = case_approvals[0]["id"]
        assert case_approvals[0]["status"] == "PENDING"
        assert agent_client.get("/api/backend/cases/CASE-0001/executions").json() == []

        # Pending execute fails 409, agent decide fails 403, manager decides + executes idempotently
        assert (
            mgr_client.post(
                f"/api/backend/approvals/{approval_id}/execute",
                json={"timeout_seconds": 5},
                headers=csrf_headers(mgr_client, {"Idempotency-Key": "e2e-exec-1"}),
            ).status_code
            == 409
        )
        assert (
            agent_client.post(
                f"/api/backend/approvals/{approval_id}/decision",
                json={"decision": "APPROVED"},
                headers=csrf_headers(agent_client),
            ).status_code
            == 403
        )
        assert (
            mgr_client.post(
                f"/api/backend/approvals/{approval_id}/decision",
                json={"decision": "APPROVED", "reviewer_comment": "Approved by mgr"},
                headers=csrf_headers(mgr_client),
            ).status_code
            == 200
        )
        exec_res = mgr_client.post(
            f"/api/backend/approvals/{approval_id}/execute",
            json={"timeout_seconds": 5},
            headers=csrf_headers(mgr_client, {"Idempotency-Key": "e2e-exec-2"}),
        )
        assert exec_res.status_code == 200
        assert exec_res.json()["status"] == "EXECUTION_SUCCEEDED"

        # End Eve session via BFF
        assert (
            agent_client.post(
                f"/api/eve/v1/session/{hitl_id}/end",
                json={"reason": "e2e_done"},
                headers=csrf_headers(agent_client),
            ).status_code
            in (200, 202)
        )

        # 6. Admin provisioning -> newly provisioned user logs in via BFF + tenant isolation
        assert (
            ops_client.post(
                "/api/backend/users",
                json={
                    "username": "unauth_create",
                    "display_name": "Blocked",
                    "password": "Password123!",
                    "role": "support_agent",
                },
                headers=csrf_headers(ops_client),
            ).status_code
            == 403
        )
        prov = admin_client.post(
            "/api/backend/users",
            json={
                "username": "e2e_new_mgr",
                "display_name": "New Provisioned Mgr",
                "password": "NewMgrPassword123!",
                "role": "support_manager",
            },
            headers=csrf_headers(admin_client),
        )
        assert prov.status_code == 201
        assert "password" not in prov.text
        new_mgr_client, _ = login_client("e2e_new_mgr", "NewMgrPassword123!")
        assert new_mgr_client.get("/api/auth/me").json()["principal"]["username"] == "e2e_new_mgr"

        # Cross-tenant UUID lookup denied (404)
        assert tenant_b_client.get(f"/api/backend/cases/{case_3_uuid}").status_code == 404

        # 7. Audit Explorer + tamper detection on disposable PostgreSQL
        assert agent_client.get("/api/backend/audit/logs").status_code == 403
        audit_list = ops_client.get("/api/backend/audit/logs?limit=5&offset=0").json()
        assert audit_list["total"] >= 10
        verify_ok = ops_client.get("/api/backend/audit/verify").json()
        assert verify_ok["valid"] is True
        assert verify_ok["errors"] == []

        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE audit_logs SET action = 'TAMPERED_ACTION' "
                    "WHERE sequence_number = 1"
                )
            )
        verify_tampered = ops_client.get("/api/backend/audit/verify")
        assert verify_tampered.status_code == 200
        assert verify_tampered.json()["valid"] is False
        assert len(verify_tampered.json()["errors"]) >= 1

        # 8. Logout clears session
        assert (
            admin_client.post(
                "/api/auth/logout", headers=csrf_headers(admin_client)
            ).status_code
            == 200
        )
        assert admin_client.get("/api/auth/me").status_code == 401

        clients = (
            anon,
            admin_client,
            ops_client,
            mgr_client,
            agent_client,
            tenant_b_client,
            new_mgr_client,
        )
        for client_obj in clients:
            client_obj.close()
    finally:
        for proc in (web_proc, eve_proc, api_proc):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        reset_engine_cache()
        get_settings.cache_clear()
        subprocess.run(
            [str(pg_ctl_bin), "-D", str(data_dir), "stop", "-m", "immediate"],
            check=False,
            capture_output=True,
        )
        shutil.rmtree(data_dir, ignore_errors=True)
