import asyncio
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import require_verified_user
from app.core.config import Settings
from app.core.database import get_db_session
from app.db.models import (
    UserProfileORM,
    WorkspaceInvitationORM,
    WorkspaceMemberORM,
    WorkspaceORM,
)
from app.main import app
from app.services.indexing_service import collect_index_candidates
from app.services.notification_service import list_notifications
from app.services.semantic_search_service import semantic_search
from app.services.workspace_service import (
    accept_invitation,
    create_invitation,
    list_user_workspaces,
    update_member_role_or_status,
)

pytestmark = pytest.mark.no_auth_override


def _make_user(uid, email):
    now = datetime.now(timezone.utc)
    return UserProfileORM(
        id=uid,
        email=email,
        full_name=email.split("@")[0],
        is_active=True,
        email_verified=True,
        last_login_at=now,
        created_at=now,
        updated_at=now,
    )


def _make_ws(ws_id, code, owner_id):
    now = datetime.now(timezone.utc)
    return WorkspaceORM(
        id=ws_id,
        workspace_code=code,
        name=f"Workspace {code}",
        slug=code.lower(),
        owner_user_id=owner_id,
        is_demo_workspace=(code == "WSP-DEMO-001"),
        is_active=True,
        settings_json={},
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_new_user_receives_empty_workspaces_and_no_demo_access():
    user = _make_user(uuid.uuid4(), "newuser@company.com")
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock(all=lambda: []))
    res = await list_user_workspaces(session, user, Settings())
    assert res == []


@pytest.mark.asyncio
async def test_cross_workspace_access_missing_invalid_and_spoofed_header_fail_closed():
    user_a = _make_user(uuid.uuid4(), "a@company.com")
    ws_b_id = uuid.uuid4()

    session = MagicMock()
    # User A is NOT a member of Workspace B
    session.scalar = AsyncMock(side_effect=[_make_ws(ws_b_id, "WSP-B", uuid.uuid4()), None])

    async def override_db():
        yield session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_verified_user] = lambda: user_a
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Scenario 6a: Missing X-Workspace-Id -> 403
            r_missing = await client.get("/api/v1/workspaces/current")
            assert r_missing.status_code == 403

            # Scenario 6b: Malformed X-Workspace-Id -> 400
            r_bad = await client.get(
                "/api/v1/workspaces/current", headers={"X-Workspace-Id": "not-a-uuid"}
            )
            assert r_bad.status_code == 400

            # Scenario 1 & 5: User A spoofing Workspace B X-Workspace-Id -> 403
            r_spoof = await client.get(
                "/api/v1/workspaces/current", headers={"X-Workspace-Id": str(ws_b_id)}
            )
            assert r_spoof.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_member_role_denied_admin_and_owner_operations():
    user_m = _make_user(uuid.uuid4(), "member@company.com")
    ws_id = uuid.uuid4()
    ws = _make_ws(ws_id, "WSP-A", uuid.uuid4())
    now = datetime.now(timezone.utc)
    member_row = WorkspaceMemberORM(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        user_id=user_m.id,
        role="member",
        status="active",
        joined_at=now,
        created_at=now,
        updated_at=now,
    )

    session = MagicMock()
    session.scalar = AsyncMock(side_effect=[ws, member_row, ws, member_row, ws, member_row])

    async def override_db():
        yield session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_verified_user] = lambda: user_m
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {"X-Workspace-Id": str(ws_id)}
            # Scenario 2: member cannot invite, approve, or record payment
            r1 = await client.post(
                "/api/v1/workspaces/current/invitations",
                headers=headers,
                json={"email": "x@company.com", "role": "member"},
            )
            assert r1.status_code == 403

            r2 = await client.post(
                "/api/v1/approvals/APR-1/decision",
                headers=headers,
                json={"decision": "approved", "reviewed_by": "member"},
            )
            assert r2.status_code == 403

            r3 = await client.post(
                "/api/v1/financial-intelligence/payments/record",
                headers=headers,
                json={
                    "invoice_id": "INV-1",
                    "entry_type": "payment",
                    "amount_paid": "100.00",
                    "payment_date": "2026-12-08",
                    "recorded_by": "member",
                },
            )
            assert r3.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_concurrent_requests_different_workspaces_zero_leakage():
    user_a = _make_user(uuid.uuid4(), "a@company.com")
    user_b = _make_user(uuid.uuid4(), "b@company.com")
    ws_a_id = uuid.uuid4()
    ws_b_id = uuid.uuid4()
    ws_a = _make_ws(ws_a_id, "WSP-A", user_a.id)
    ws_b = _make_ws(ws_b_id, "WSP-B", user_b.id)
    now = datetime.now(timezone.utc)

    async def fake_current_user():
        return user_a

    async def override_db():
        s = MagicMock()

        async def _scalar(stmt):
            params = stmt.compile().params
            vals = list(params.values())
            is_ws_b = ws_b_id in vals
            if "workspace_members" in str(stmt):
                return WorkspaceMemberORM(
                    id=uuid.uuid4(),
                    workspace_id=ws_b_id if is_ws_b else ws_a_id,
                    user_id=user_a.id,
                    role="admin" if is_ws_b else "owner",
                    status="active",
                    joined_at=now,
                    created_at=now,
                    updated_at=now,
                )
            return ws_b if is_ws_b else ws_a

        s.scalar = AsyncMock(side_effect=_scalar)
        yield s

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_verified_user] = fake_current_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ra, rb = await asyncio.gather(
                client.get("/api/v1/workspaces/current", headers={"X-Workspace-Id": str(ws_a_id)}),
                client.get("/api/v1/workspaces/current", headers={"X-Workspace-Id": str(ws_b_id)}),
            )
            assert ra.status_code == 200 and ra.json()["id"] == str(ws_a_id)
            assert rb.status_code == 200 and rb.json()["id"] == str(ws_b_id)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_semantic_search_and_background_jobs_apply_workspace_filter():
    ws_a_id = uuid.uuid4()
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock(all=lambda: []))

    with patch("app.services.semantic_search_service.encode_texts", AsyncMock(return_value=[[0.1] * 1024])):
        await semantic_search("test query", session, Settings(SIE_BASE_URL="http://sie"), workspace_id=ws_a_id)
    stmt_sql = str(session.execute.call_args.args[0])
    assert "document_embeddings.workspace_id" in stmt_sql

    # Indexing job scopes by workspace_id
    idx_session = MagicMock()
    idx_session.scalars = AsyncMock(return_value=MagicMock(all=lambda: []))
    await collect_index_candidates(idx_session, Settings(), source_types=["invoice"], workspace_id=ws_a_id)
    idx_sql = str(idx_session.scalars.call_args.args[0])
    assert "invoices.workspace_id" in idx_sql

    # Notifications listing scopes by workspace_id
    ntf_session = MagicMock()
    ntf_session.scalars = AsyncMock(return_value=MagicMock(all=lambda: []))
    ntf_session.scalar = AsyncMock(return_value=0)
    await list_notifications(ntf_session, Settings(), workspace_id=ws_a_id)
    ntf_sql = str(ntf_session.scalars.call_args.args[0])
    assert "notifications.workspace_id" in ntf_sql


@pytest.mark.asyncio
async def test_invitation_security_and_last_owner_protection():
    ws_id = uuid.uuid4()
    owner = _make_user(uuid.uuid4(), "owner@company.com")
    invitee = _make_user(uuid.uuid4(), "invitee@company.com")
    wrong_user = _make_user(uuid.uuid4(), "other@company.com")

    # Create invitation -> raw token not stored, SHA-256 stored
    added = []
    s_create = MagicMock()
    s_create.add = MagicMock(side_effect=lambda o: added.append(o))
    s_create.commit = AsyncMock()
    created = await create_invitation(s_create, ws_id, owner, "invitee@company.com", "admin", Settings())
    raw_tok = created["invite_token"]
    inv_orm = added[0]
    assert inv_orm.token_hash == hashlib.sha256(raw_tok.encode()).hexdigest()

    # Wrong email user -> PermissionError (403)
    s_wrong = MagicMock()
    s_wrong.scalar = AsyncMock(return_value=inv_orm)
    with pytest.raises(PermissionError):
        await accept_invitation(s_wrong, wrong_user, raw_tok, Settings())

    # Valid invitee accepts -> single use
    s_ok = MagicMock()
    s_ok.scalar = AsyncMock(side_effect=[inv_orm, None])
    s_ok.add = MagicMock()
    s_ok.commit = AsyncMock()
    acc = await accept_invitation(s_ok, invitee, raw_tok, Settings())
    assert acc["status"] == "accepted"

    # Replay -> FileExistsError (409)
    s_replay = MagicMock()
    s_replay.scalar = AsyncMock(return_value=inv_orm)
    with pytest.raises(FileExistsError):
        await accept_invitation(s_replay, invitee, raw_tok, Settings())

    # Expired invitation -> ValueError (400)
    exp_inv = WorkspaceInvitationORM(
        id=uuid.uuid4(),
        invitation_id="INVIT-EXP",
        workspace_id=ws_id,
        email="invitee@company.com",
        role="member",
        token_hash="abc",
        status="pending",
        invited_by=owner.id,
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    s_exp = MagicMock()
    s_exp.scalar = AsyncMock(return_value=exp_inv)
    s_exp.commit = AsyncMock()
    with pytest.raises(ValueError, match="expired"):
        await accept_invitation(s_exp, invitee, "any", Settings())

    # Last-owner protection: cannot demote or suspend last active owner
    only_owner = WorkspaceMemberORM(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        user_id=owner.id,
        role="owner",
        status="active",
        joined_at=datetime.now(timezone.utc),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    s_own = MagicMock()
    s_own.scalar = AsyncMock(return_value=only_owner)
    s_own.scalars = AsyncMock(return_value=MagicMock(all=lambda: [only_owner]))
    with pytest.raises(ValueError, match="at least one active owner"):
        await update_member_role_or_status(s_own, ws_id, owner, only_owner.id, new_role="member")
    with pytest.raises(ValueError, match="at least one active owner"):
        await update_member_role_or_status(s_own, ws_id, owner, only_owner.id, new_status="suspended")


@pytest.mark.asyncio
async def test_f1_business_routers_filter_by_workspace_id_and_deny_cross_tenant():
    """F1: All business routers require workspace context and filter queries by workspace_id."""
    user_a = _make_user(uuid.uuid4(), "a@company.com")
    ws_a_id = uuid.uuid4()
    ws_a = _make_ws(ws_a_id, "WSP-A", user_a.id)
    now = datetime.now(timezone.utc)
    member_a = WorkspaceMemberORM(
        id=uuid.uuid4(),
        workspace_id=ws_a_id,
        user_id=user_a.id,
        role="owner",
        status="active",
        joined_at=now,
        created_at=now,
        updated_at=now,
    )

    executed_sqls = []

    def _make_session():
        s = MagicMock()

        async def _scalar(stmt):
            sql = str(stmt)
            executed_sqls.append(sql)
            if "FROM workspaces" in sql:
                return ws_a
            if "FROM workspace_members" in sql:
                return member_a
            if "count(" in sql.lower() or "coalesce(" in sql.lower():
                return 0
            return None

        async def _scalars(stmt):
            executed_sqls.append(str(stmt))
            return MagicMock(all=lambda: [])

        async def _execute(stmt):
            executed_sqls.append(str(stmt))
            return MagicMock(all=lambda: [])

        s.scalar = AsyncMock(side_effect=_scalar)
        s.scalars = AsyncMock(side_effect=_scalars)
        s.execute = AsyncMock(side_effect=_execute)
        return s

    async def override_db():
        yield _make_session()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_verified_user] = lambda: user_a
    headers = {"X-Workspace-Id": str(ws_a_id)}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Missing header fails closed on business endpoints
            r_no_ws = await client.get("/api/v1/dashboard/summary")
            assert r_no_ws.status_code == 403

            endpoints_200 = [
                "/api/v1/dashboard/summary",
                "/api/v1/vendors",
                "/api/v1/purchase-orders",
                "/api/v1/purchase-orders/summary",
                "/api/v1/goods-receipts",
                "/api/v1/invoices",
                "/api/v1/document-batches",
                "/api/v1/reconciliation",
                "/api/v1/investigations",
                "/api/v1/approvals",
                "/api/v1/financial-intelligence/dashboard",
                "/api/v1/financial-intelligence/payables",
                "/api/v1/financial-intelligence/ageing",
                "/api/v1/financial-intelligence/payment-planner",
                "/api/v1/financial-intelligence/cash-flow",
                "/api/v1/financial-intelligence/vendor-risk",
                "/api/v1/action-center",
                "/api/v1/semantic-search/index-stats",
            ]
            for ep in endpoints_200:
                executed_sqls.clear()
                resp = await client.get(ep, headers=headers)
                assert resp.status_code == 200, f"{ep} failed: {resp.status_code} {resp.text}"
                biz_sqls = [
                    q for q in executed_sqls if "FROM workspaces" not in q and "FROM workspace_members" not in q
                ]
                assert biz_sqls, f"{ep} executed no business SQL"
                assert all(".workspace_id" in q for q in biz_sqls), f"{ep} had unscoped SQL: {biz_sqls}"

            # Cross-workspace detail lookups return 404 when record is not in ws_a
            for ep_404 in [
                "/api/v1/vendors/VND-OTHER",
                "/api/v1/purchase-orders/PO-OTHER",
                "/api/v1/goods-receipts/GRN-OTHER",
                "/api/v1/invoices/INV-OTHER",
                "/api/v1/reconciliation/REC-OTHER",
                "/api/v1/investigations/INVG-OTHER",
                "/api/v1/financial-intelligence/vendor-risk/VND-OTHER",
                "/api/v1/action-center/ACT-OTHER",
            ]:
                resp = await client.get(ep_404, headers=headers)
                assert resp.status_code == 404, f"{ep_404} expected 404, got {resp.status_code}"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_f3_invitation_email_context_and_f4_notification_scoping():
    """F3: apply_rls_user_context sets app.current_user_email; F4: notification mutations scope by workspace_id."""
    from app.core.database import apply_rls_user_context
    from app.services.notification_service import (
        dismiss_notification,
        get_notification_detail,
        mark_all_notifications_read,
        set_notification_read,
    )

    from sqlalchemy.ext.asyncio import AsyncSession

    uid = uuid.uuid4()
    s_ctx = MagicMock(spec=AsyncSession)
    s_ctx.execute = AsyncMock()
    await apply_rls_user_context(s_ctx, str(uid), Settings(), user_email="invitee@company.com")
    all_calls = " ".join(
        c.args[0].text if hasattr(c.args[0], "text") else str(c.args[0])
        for c in s_ctx.execute.call_args_list
    )
    assert "app.current_user_email" in all_calls

    ws_id = uuid.uuid4()
    s_ntf = MagicMock()
    s_ntf.scalar = AsyncMock(return_value=None)
    s_ntf.scalars = AsyncMock(return_value=MagicMock(all=lambda: []))
    s_ntf.add = MagicMock()
    s_ntf.commit = AsyncMock()

    with pytest.raises(LookupError):
        await get_notification_detail(s_ntf, "NTF-OTHER", workspace_id=ws_id)
    assert "notifications.workspace_id" in str(s_ntf.scalar.call_args.args[0])

    with pytest.raises(LookupError):
        await set_notification_read(s_ntf, "NTF-OTHER", True, "actor", workspace_id=ws_id)
    assert "notifications.workspace_id" in str(s_ntf.scalar.call_args.args[0])

    with pytest.raises(LookupError):
        await dismiss_notification(s_ntf, "NTF-OTHER", "actor", workspace_id=ws_id)
    assert "notifications.workspace_id" in str(s_ntf.scalar.call_args.args[0])

    await mark_all_notifications_read(s_ntf, "actor", workspace_id=ws_id)
    assert "notifications.workspace_id" in str(s_ntf.scalars.call_args.args[0])
    added_audit = s_ntf.add.call_args.args[0]
    assert added_audit.workspace_id == ws_id


def test_f2_f3_f6_migration_0013_security_invariants():
    """F2/F3/F6: Verify 0013 migration SQL/source preserves NOBYPASSRLS, email RLS, and drops global uniqueness."""
    from pathlib import Path

    m0013 = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0013_phase4_m2_not_null_rls_and_runtime_role.py"
    text = m0013.read_text(encoding="utf-8")

    # F2: NOBYPASSRLS runtime role, no hardcoded password
    assert "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS" in text
    assert "GRANT vyaparsetu_app TO vyaparsetu_runtime" in text
    assert "WITH PASSWORD" not in text.upper()
    assert "PASSWORD '" not in text.upper()

    # F3: Split invitation policies with app.current_user_email
    assert "workspace_invitations_select" in text
    assert "workspace_invitations_insert" in text
    assert "workspace_invitations_update" in text
    assert "app.current_user_email" in text

    # F6: Drops legacy global unique constraints/indexes and invoices_po_number_fkey
    for legacy_name in [
        "invoices_po_number_fkey",
        "vendors_gstin_key",
        "uq_vendors_gstin",
        "purchase_orders_po_number_key",
        "uq_purchase_orders_po_number",
        "reconciliations_reconciliation_number_key",
        "uq_reconciliations_reconciliation_number",
        "uq_notifications_dedup_key",
        "uq_notification_preferences_key",
        "uq_document_embeddings_source_model",
    ]:
        assert legacy_name in text


def test_db_safety_guards_prevent_prod_mixup():
    """Staging safety checks block prod refs, mismatched refs, and postgres runtime URLs."""
    from app.core.db_safety import verify_migration_target_safety

    mig = "postgresql+asyncpg://postgres.stgref123:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    rt_ok = "postgresql+asyncpg://vyaparsetu_runtime.stgref123:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    rt_pg = "postgresql+asyncpg://postgres.stgref123:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"

    summary = verify_migration_target_safety(
        migration_url=mig,
        runtime_url=rt_ok,
        app_env="staging",
        expected_project_ref="stgref123",
        blocked_project_refs="prodref999",
    )
    assert summary.project_ref == "stgref123"

    # Blocked production ref
    with pytest.raises(RuntimeError, match="BLOCKED_DB_PROJECT_REFS"):
        verify_migration_target_safety(
            migration_url="postgresql+asyncpg://postgres.prodref999:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres",
            runtime_url=rt_ok,
            app_env="staging",
            blocked_project_refs="prodref999",
        )

    # Mismatched expected ref
    with pytest.raises(RuntimeError, match="STAGING_EXPECTED_PROJECT_REF"):
        verify_migration_target_safety(
            migration_url=mig,
            runtime_url=rt_ok,
            app_env="staging",
            expected_project_ref="otherref",
        )

    # Staging runtime using postgres instead of vyaparsetu_runtime
    with pytest.raises(RuntimeError, match="vyaparsetu_runtime"):
        verify_migration_target_safety(
            migration_url=mig,
            runtime_url=rt_pg,
            app_env="staging",
            expected_project_ref="stgref123",
        )

    # Staging requires STAGING_EXPECTED_PROJECT_REF and non-placeholder DATABASE_URL
    with pytest.raises(RuntimeError, match="STAGING_EXPECTED_PROJECT_REF"):
        verify_migration_target_safety(
            migration_url=mig,
            runtime_url=rt_ok,
            app_env="staging",
            expected_project_ref=None,
        )

    with pytest.raises(RuntimeError, match="template placeholders"):
        verify_migration_target_safety(
            migration_url=mig,
            runtime_url="postgresql+asyncpg://vyaparsetu_runtime.<staging_project_ref>:<password>@host:5432/postgres",
            app_env="staging",
            expected_project_ref="stgref123",
        )


def test_migrations_execute_single_sql_statement_per_call():
    """Prevent asyncpg PostgresSyntaxError: cannot insert multiple commands into a prepared statement."""
    from pathlib import Path
    from alembic import op
    import importlib.util

    versions_dir = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    for mig_path in sorted(versions_dir.glob("*.py")):
        spec = importlib.util.spec_from_file_location(mig_path.stem, mig_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        captured_sql = []
        orig_execute = op.execute

        def _capture_execute(sql_obj, *args, **kwargs):
            sql_str = sql_obj.text if hasattr(sql_obj, "text") else str(sql_obj)
            captured_sql.append(sql_str)

        # Monkeypatch op helpers to dry-run upgrade() and downgrade() without DB
        orig_attrs = {}
        for fn_name in (
            "execute",
            "alter_column",
            "create_unique_constraint",
            "drop_constraint",
            "create_table",
            "drop_table",
            "create_index",
            "drop_index",
            "add_column",
            "drop_column",
            "create_foreign_key",
        ):
            orig_attrs[fn_name] = getattr(op, fn_name)
            setattr(op, fn_name, _capture_execute if fn_name == "execute" else (lambda *a, **kw: None))

        try:
            mod.upgrade()
            mod.downgrade()
        finally:
            for fn_name, orig_fn in orig_attrs.items():
                setattr(op, fn_name, orig_fn)

        for sql_str in captured_sql:
            stripped = sql_str.strip()
            if stripped.upper().startswith("DO $$"):
                assert stripped.count("$$") == 2, f"{mig_path.name}: unexpected DO $$ block: {stripped[:80]}"
                continue
            # Split by ';' and ensure at most 1 non-empty statement
            parts = [p.strip() for p in stripped.split(";") if p.strip()]
            assert len(parts) <= 1, (
                f"{mig_path.name} has multi-statement op.execute() incompatible with asyncpg: {parts}"
            )


def test_alembic_does_not_silently_fallback_to_database_url():
    """MIGRATION_DATABASE_URL must never silently fall back to runtime DATABASE_URL."""
    from pathlib import Path

    env_py = (Path(__file__).resolve().parents[1] / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "will not silently fall back to DATABASE_URL" in env_py
    assert "MIGRATION_DATABASE_URL or \"\").strip() or (settings.DATABASE_URL" not in env_py


def test_db_safety_rejects_malformed_angle_bracket_hostname():
    """Reject stray '<' or '>' in parsed DB hostname before DNS/socket connection."""
    from app.core.db_safety import verify_migration_target_safety

    bad_mig = "postgresql+asyncpg://postgres.stgref123:pw@<aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres"
    rt_ok = "postgresql+asyncpg://vyaparsetu_runtime.stgref123:pw@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres"
    with pytest.raises(RuntimeError, match="invalid characters"):
        verify_migration_target_safety(
            migration_url=bad_mig,
            runtime_url=rt_ok,
            app_env="staging",
            expected_project_ref="stgref123",
        )


def test_build_asyncpg_url_preserves_project_ref_username_and_url_encoded_password():
    """Ensure build_asyncpg_url and SQLAlchemy make_url preserve pooler username and %XX passwords."""
    from sqlalchemy.engine import make_url
    from app.core.database import build_asyncpg_url

    raw = "postgresql://postgres.stgref123:p%40ss%23w%25rd@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres?sslmode=require"
    built = build_asyncpg_url(raw)
    u = make_url(built)
    assert u.username == "postgres.stgref123"
    assert u.password == "p@ss#w%rd"
    assert u.host == "aws-0-ap-northeast-2.pooler.supabase.com"
    assert u.port == 5432


def test_verify_staging_with_runtime_password_preserves_role_and_special_chars():
    """Ensure _with_runtime_password keeps vyaparsetu_runtime.<ref> and URL-encodes special chars."""
    from sqlalchemy.engine import make_url
    from scripts.verify_staging_m2 import _with_runtime_password

    base_rt = "postgresql+asyncpg://vyaparsetu_runtime.stgref123:oldpw@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres"
    secret = "rt@Pass#100%!'test:colon"
    updated = _with_runtime_password(base_rt, secret)
    u = make_url(updated)
    assert u.username == "vyaparsetu_runtime.stgref123"
    assert u.password == secret
    assert u.host == "aws-0-ap-northeast-2.pooler.supabase.com"
    assert u.port == 5432

    from scripts.verify_staging_m2 import _extract_url_password

    assert _extract_url_password(updated) == secret


def test_runtime_password_source_precedence_and_alter_role_statement(monkeypatch):
    """Ensure stale STAGING_RUNTIME_PASSWORD is ignored by default and ALTER ROLE is password-only."""
    from pathlib import Path
    from scripts.verify_staging_m2 import _resolve_runtime_password

    base_rt = "postgresql+asyncpg://vyaparsetu_runtime.stgref123:urlpw123@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres"
    monkeypatch.setenv("STAGING_RUNTIME_PASSWORD", "stale_env_pw")

    # Default ignores stale env var and uses DATABASE_URL password deterministically
    pw, src = _resolve_runtime_password(base_rt, project_ref="stgref123")
    assert pw == "urlpw123"
    assert src == "DATABASE_URL_FROM_ENV_FILE"

    # Explicit opt-in uses STAGING_RUNTIME_PASSWORD
    pw_env, src_env = _resolve_runtime_password(base_rt, use_env_password=True, project_ref="stgref123")
    assert pw_env == "stale_env_pw"
    assert src_env == "STAGING_RUNTIME_PASSWORD_ENV"

    # ALTER ROLE password statement in verify_staging_m2.py must be password-only (no SUPERUSER/BYPASSRLS flags)
    script_text = (Path(__file__).resolve().parents[1] / "scripts" / "verify_staging_m2.py").read_text(
        encoding="utf-8"
    )
    alter_lines = [ln for ln in script_text.splitlines() if "ALTER ROLE vyaparsetu_runtime WITH" in ln]
    assert alter_lines == ['                    f"ALTER ROLE vyaparsetu_runtime WITH PASSWORD \'{escaped}\'"']


def test_migration_0014_operation_order_and_revision_length():
    """Verify 0014 revision <= 32 chars, checks duplicates first, creates uq_grn_ws_grn_number, then drops legacy."""
    from pathlib import Path
    import importlib.util

    m0014 = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0014_phase4_m2_drop_legacy_global_unique.py"
    )
    text = m0014.read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("m0014", m0014)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert len(mod.revision) <= 32
    assert mod.down_revision == "0013_phase4_m2_rls_runtime"

    idx_dup_check = text.index("HAVING COUNT(*) > 1")
    idx_create_uq = text.index('"uq_grn_ws_grn_number"')
    idx_drop_grn_uq = text.index("DROP CONSTRAINT IF EXISTS uq_goods_receipts_grn_number")
    idx_drop_idx = text.index("DROP INDEX IF EXISTS ix_goods_receipts_grn_number")
    idx_create_idx = text.index("CREATE INDEX IF NOT EXISTS ix_goods_receipts_grn_number")

    assert idx_dup_check < idx_create_uq < idx_drop_grn_uq < idx_drop_idx < idx_create_idx
    assert "DROP CONSTRAINT IF EXISTS uq_vendors_gstin" in text
    assert "DROP CONSTRAINT IF EXISTS uq_purchase_orders_po_number" in text
    assert "DROP CONSTRAINT IF EXISTS uq_reconciliations_reconciliation_number" in text


@pytest.mark.asyncio
async def test_h1_admin_cannot_demote_or_suspend_owner_while_owner_and_member_flows_work():
    """H1: Only workspace owners can modify an owner's role or status."""
    ws_id = uuid.uuid4()
    admin_user = _make_user(uuid.uuid4(), "admin@company.com")
    owner1_user = _make_user(uuid.uuid4(), "owner1@company.com")
    owner2_user = _make_user(uuid.uuid4(), "owner2@company.com")
    ordinary_user = _make_user(uuid.uuid4(), "member@company.com")
    ws = _make_ws(ws_id, "WSP-H1", owner1_user.id)
    now = datetime.now(timezone.utc)

    admin_member = WorkspaceMemberORM(
        id=uuid.uuid4(), workspace_id=ws_id, user_id=admin_user.id,
        role="admin", status="active", joined_at=now, created_at=now, updated_at=now,
    )
    owner1_member = WorkspaceMemberORM(
        id=uuid.uuid4(), workspace_id=ws_id, user_id=owner1_user.id,
        role="owner", status="active", joined_at=now, created_at=now, updated_at=now,
    )
    owner2_member = WorkspaceMemberORM(
        id=uuid.uuid4(), workspace_id=ws_id, user_id=owner2_user.id,
        role="owner", status="active", joined_at=now, created_at=now, updated_at=now,
    )
    ordinary_member = WorkspaceMemberORM(
        id=uuid.uuid4(), workspace_id=ws_id, user_id=ordinary_user.id,
        role="member", status="active", joined_at=now, created_at=now, updated_at=now,
    )

    state = {"actor": admin_user, "actor_member": admin_member, "target": owner2_member}

    def _make_session():
        s = MagicMock()

        async def _scalar(stmt):
            sql = str(stmt)
            if "FROM workspaces" in sql:
                return ws
            if "FROM workspace_members" in sql:
                if "workspace_members.user_id =" in sql:
                    return state["actor_member"]
                return state["target"]
            return None

        s.scalar = AsyncMock(side_effect=_scalar)
        s.scalars = AsyncMock(return_value=MagicMock(all=lambda: [owner1_member, owner2_member]))
        s.add = MagicMock()
        s.commit = AsyncMock()
        return s

    async def override_db():
        yield _make_session()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_verified_user] = lambda: state["actor"]
    headers = {"X-Workspace-Id": str(ws_id)}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Admin attempts to demote an owner -> 403
            r_demote = await client.patch(
                f"/api/v1/workspaces/current/members/{owner2_member.id}",
                headers=headers,
                json={"role": "member"},
            )
            assert r_demote.status_code == 403

            # 2. Admin attempts to suspend an owner -> 403
            r_suspend = await client.patch(
                f"/api/v1/workspaces/current/members/{owner2_member.id}",
                headers=headers,
                json={"status": "suspended"},
            )
            assert r_suspend.status_code == 403

            # 3. Admin can still modify an ordinary member -> 200
            state["target"] = ordinary_member
            r_member = await client.patch(
                f"/api/v1/workspaces/current/members/{ordinary_member.id}",
                headers=headers,
                json={"role": "admin"},
            )
            assert r_member.status_code == 200
            assert r_member.json()["role"] == "admin"

            # 4. Owner can legitimately modify another owner's role when >=2 owners exist -> 200
            state["actor"] = owner1_user
            state["actor_member"] = owner1_member
            state["target"] = owner2_member
            r_owner = await client.patch(
                f"/api/v1/workspaces/current/members/{owner2_member.id}",
                headers=headers,
                json={"role": "admin"},
            )
            assert r_owner.status_code == 200
            assert r_owner.json()["role"] == "admin"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_no_post_commit_session_refresh_under_set_local_rls():
    """Regression: post-commit session.refresh() runs outside SET LOCAL RLS transactions and fails."""
    from pathlib import Path
    from sqlalchemy.exc import InvalidRequestError
    from app.services.auth_service import sync_user_profile
    from app.services.jwt_service import VerifiedTokenClaims
    from app.services.workspace_service import create_workspace

    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for py_file in app_dir.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        if "session.refresh(" in text:
            offenders.append(str(py_file.relative_to(app_dir)))
    assert offenders == [], f"Unexpected session.refresh() calls found: {offenders}"

    uid = uuid.uuid4()
    existing_profile = _make_user(uid, "verified@vyaparsetu.local")
    session = AsyncMock()
    session.add = MagicMock()
    session.scalar = AsyncMock(return_value=existing_profile)
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock(side_effect=InvalidRequestError("Could not refresh instance"))

    claims = VerifiedTokenClaims(
        sub=uid,
        email="verified@vyaparsetu.local",
        email_verified=True,
        role="authenticated",
        iss="https://example.supabase.co/auth/v1",
        aud="authenticated",
        exp=9999999999,
        alg="RS256",
    )
    settings = Settings(DATABASE_URL="postgresql+asyncpg://u:p@localhost/db")
    profile = await sync_user_profile(session, claims, settings)
    assert profile.id == uid

    ws_out = await create_workspace(
        session=session,
        user=profile,
        name="Verified Workspace",
        gstin=None,
        settings=settings,
        description="Staging test",
    )
    assert ws_out["name"] == "Verified Workspace"
    assert ws_out["description"] == "Staging test"
    assert ws_out["role"] == "owner"
    session.refresh.assert_not_awaited()
