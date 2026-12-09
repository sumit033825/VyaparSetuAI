"""
Real PostgreSQL 17 integration tests for Phase 4 M2 (RLS, NOBYPASSRLS, composite FKs, and all 9 scenarios).

Skipped by default in mocked unit runs. Executed against an isolated staging DB via:
  VYAPARSETU_ENV_FILE=.env.staging RUN_PG_STAGING_TESTS=1 pytest -m postgres_staging -v
"""

import asyncio
import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.database import (
    _build_connect_args,
    apply_rls_user_context,
    apply_rls_workspace_context,
    build_asyncpg_url,
)
from app.core.db_safety import extract_db_target_summary
from app.db.models import (
    AuditLogORM,
    DocumentEmbeddingORM,
    GoodsReceiptORM,
    InvoiceORM,
    NotificationORM,
    PaymentRecordORM,
    PurchaseOrderORM,
    ReconciliationORM,
    UserProfileORM,
    VendorORM,
    WorkspaceInvitationORM,
    WorkspaceMemberORM,
    WorkspaceORM,
)

pytestmark = [
    pytest.mark.postgres_staging,
    pytest.mark.no_auth_override,
    pytest.mark.skipif(
        os.environ.get("RUN_PG_STAGING_TESTS") != "1",
        reason="Real PostgreSQL staging tests skipped unless RUN_PG_STAGING_TESTS=1",
    ),
]


def _get_staging_settings() -> Settings:
    settings = Settings()
    if settings.APP_ENV.strip().lower() != "staging":
        pytest.fail(f"Refusing to run staging PG tests when APP_ENV='{settings.APP_ENV}' (must be 'staging').")
    summary = extract_db_target_summary(settings.DATABASE_URL)
    if summary.username.startswith("postgres"):
        pytest.fail("Staging PG tests must connect as 'vyaparsetu_runtime' (NOBYPASSRLS), not 'postgres'.")
    return settings


async def _make_session_factory(settings: Settings):
    engine = create_async_engine(
        build_asyncpg_url(settings.DATABASE_URL),
        connect_args=_build_connect_args(settings),
    )
    return engine, async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


@pytest.mark.asyncio
async def test_pg_runtime_role_attributes_and_nobyassrls():
    settings = _get_staging_settings()
    engine, factory = await _make_session_factory(settings)
    try:
        async with factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT current_user, rolsuper, rolbypassrls, "
                        "pg_has_role(current_user, 'vyaparsetu_app', 'MEMBER') AS is_member "
                        "FROM pg_roles WHERE rolname = current_user"
                    )
                )
            ).first()
            assert row.current_user == "vyaparsetu_runtime"
            assert row.rolsuper is False
            assert row.rolbypassrls is False
            assert row.is_member is True
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_pg_nine_cross_tenant_scenarios_rls_fks_invitations_notifications_embeddings():
    settings = _get_staging_settings()
    engine, factory = await _make_session_factory(settings)

    uid_a = uuid.uuid4()
    uid_b = uuid.uuid4()
    uid_new = uuid.uuid4()
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    now = datetime.now(timezone.utc)
    tag = uuid.uuid4().hex[:8].upper()

    try:
        # Setup User A + Workspace A, User B + Workspace B, and New User (no workspace)
        async with factory() as s:
            await apply_rls_user_context(s, str(uid_a), settings, user_email=f"a-{tag}@example.com")
            s.add(
                UserProfileORM(
                    id=uid_a,
                    email=f"a-{tag}@example.com",
                    full_name="User A",
                    is_active=True,
                    email_verified=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        async with factory() as s:
            await apply_rls_user_context(s, str(uid_b), settings, user_email=f"b-{tag}@example.com")
            s.add(
                UserProfileORM(
                    id=uid_b,
                    email=f"b-{tag}@example.com",
                    full_name="User B",
                    is_active=True,
                    email_verified=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        async with factory() as s:
            await apply_rls_user_context(s, str(uid_new), settings, user_email=f"new-{tag}@example.com")
            s.add(
                UserProfileORM(
                    id=uid_new,
                    email=f"new-{tag}@example.com",
                    full_name="New User",
                    is_active=True,
                    email_verified=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        async with factory() as s:
            await apply_rls_user_context(s, str(uid_a), settings)
            s.add(
                WorkspaceORM(
                    id=ws_a,
                    workspace_code=f"WSP-A-{tag}",
                    name="Workspace A",
                    slug=f"ws-a-{tag.lower()}",
                    owner_user_id=uid_a,
                    is_demo_workspace=False,
                    is_active=True,
                    settings_json={},
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.flush()
            s.add(
                WorkspaceMemberORM(
                    id=uuid.uuid4(),
                    workspace_id=ws_a,
                    user_id=uid_a,
                    role="owner",
                    status="active",
                    joined_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        async with factory() as s:
            await apply_rls_user_context(s, str(uid_b), settings)
            s.add(
                WorkspaceORM(
                    id=ws_b,
                    workspace_code=f"WSP-B-{tag}",
                    name="Workspace B",
                    slug=f"ws-b-{tag.lower()}",
                    owner_user_id=uid_b,
                    is_demo_workspace=False,
                    is_active=True,
                    settings_json={},
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.flush()
            s.add(
                WorkspaceMemberORM(
                    id=uuid.uuid4(),
                    workspace_id=ws_b,
                    user_id=uid_b,
                    role="owner",
                    status="active",
                    joined_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        # Seed Vendor, Notification, and Embedding in Workspace A and Workspace B
        vnd_a = f"VND-A-{tag}"
        vnd_b = f"VND-B-{tag}"
        ntf_a = f"NTF-A-{tag}"
        emb_a = f"EMB-A-{tag}"
        emb_b = f"EMB-B-{tag}"

        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                VendorORM(
                    vendor_id=vnd_a,
                    workspace_id=ws_a,
                    name="Alpha Vendor",
                    gstin="27AABCU9603R1ZM",
                    state_code="27",
                    category="Manufacturing",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add(
                NotificationORM(
                    notification_id=ntf_a,
                    workspace_id=ws_a,
                    dedup_key=f"DEDUP-{tag}",
                    category="approval_pending",
                    severity="warning",
                    title="Alpha Alert",
                    message="Workspace A only",
                    related_record_type="vendor",
                    related_record_id=vnd_a,
                    is_read=False,
                    is_dismissed=False,
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add(
                DocumentEmbeddingORM(
                    embedding_id=emb_a,
                    workspace_id=ws_a,
                    source_type="vendor",
                    source_id=vnd_a,
                    document_text="Alpha secret manufacturing",
                    content_hash=hashlib.sha256(b"a").hexdigest(),
                    embedding_model="BAAI/bge-m3",
                    embedding=[0.1] * 1024,
                    metadata_json={},
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_b), str(ws_b), settings)
            s.add(
                VendorORM(
                    vendor_id=vnd_b,
                    workspace_id=ws_b,
                    name="Beta Vendor",
                    gstin="27AABCU9603R1ZM",  # Same GSTIN allowed across workspaces (F6!)
                    state_code="27",
                    category="Logistics",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add(
                DocumentEmbeddingORM(
                    embedding_id=emb_b,
                    workspace_id=ws_b,
                    source_type="vendor",
                    source_id=vnd_b,
                    document_text="Beta secret logistics",
                    content_hash=hashlib.sha256(b"b").hexdigest(),
                    embedding_model="BAAI/bge-m3",
                    embedding=[0.2] * 1024,
                    metadata_json={},
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        # Scenario 1 & 4: New user / missing context cannot see WSP-DEMO-001 or Workspace A/B
        async with factory() as s:
            await apply_rls_user_context(s, str(uid_new), settings)
            demo_rows = (
                await s.scalars(select(WorkspaceORM).where(WorkspaceORM.workspace_code == "WSP-DEMO-001"))
            ).all()
            assert demo_rows == []
            assert (await s.scalars(select(VendorORM))).all() == []

        # Scenario 3: Cross-workspace INSERT/SELECT/UPDATE/DELETE blocked by RLS
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            # Cannot see Workspace B vendor or embedding
            assert await s.scalar(select(VendorORM).where(VendorORM.vendor_id == vnd_b)) is None
            assert (
                await s.scalar(select(DocumentEmbeddingORM).where(DocumentEmbeddingORM.embedding_id == emb_b))
                is None
            )
            # Cannot INSERT into Workspace B
            s.add(
                VendorORM(
                    vendor_id=f"VND-SPOOF-{tag}",
                    workspace_id=ws_b,
                    name="Spoof",
                    gstin="29AAACK7712M1Z3",
                    state_code="29",
                    category="Test",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(DBAPIError):
                await s.commit()
            await s.rollback()

        # Scenario 6: Composite FK blocks Invoice in Workspace A referencing Vendor in Workspace B
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                InvoiceORM(
                    invoice_id=f"INV-XFK-{tag}",
                    workspace_id=ws_a,
                    vendor_id=vnd_b,  # Belongs to Workspace B!
                    invoice_number=f"INV-{tag}",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                await s.commit()
            await s.rollback()

        # Scenario 5: Pool reuse safety — SET LOCAL resets after commit
        async with factory() as s:
            # No apply_rls_workspace_context call
            assert (await s.scalars(select(VendorORM))).all() == []

        # Scenario 7: audit_logs & payment_records are append-only (UPDATE/DELETE denied)
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            with pytest.raises(DBAPIError):
                await s.execute(text("DELETE FROM audit_logs WHERE 1=0"))
            await s.rollback()
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            with pytest.raises(DBAPIError):
                await s.execute(text("UPDATE payment_records SET status = 'void' WHERE 1=0"))
            await s.rollback()

        # Scenario 8: Invitation acceptance under RLS using app.current_user_email (F3)
        raw_token = f"tok-{tag}"
        tok_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        invit_id = f"INVIT-{tag}"
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                WorkspaceInvitationORM(
                    id=uuid.uuid4(),
                    invitation_id=invit_id,
                    workspace_id=ws_a,
                    email=f"new-{tag}@example.com",
                    role="member",
                    token_hash=tok_hash,
                    status="pending",
                    invited_by=uid_a,
                    expires_at=now + timedelta(hours=24),
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        # Wrong email cannot see invitation
        async with factory() as s:
            await apply_rls_user_context(s, str(uid_b), settings, user_email=f"b-{tag}@example.com")
            assert (
                await s.scalar(select(WorkspaceInvitationORM).where(WorkspaceInvitationORM.token_hash == tok_hash))
                is None
            )

        # Invitee email CAN see and accept invitation without workspace context
        async with factory() as s:
            await apply_rls_user_context(s, str(uid_new), settings, user_email=f"new-{tag}@example.com")
            inv_row = await s.scalar(
                select(WorkspaceInvitationORM).where(WorkspaceInvitationORM.token_hash == tok_hash)
            )
            assert inv_row is not None
            inv_row.status = "accepted"
            inv_row.accepted_at = now
            await s.commit()

        # Notification update under RLS in Workspace A vs B
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_b), str(ws_b), settings)
            assert (
                await s.scalar(select(NotificationORM).where(NotificationORM.notification_id == ntf_a))
                is None
            )

        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            ntf_row = await s.scalar(select(NotificationORM).where(NotificationORM.notification_id == ntf_a))
            assert ntf_row is not None
            ntf_row.is_read = True
            await s.commit()

        # Scenario 9: Concurrent async reads across Workspace A & B
        async def _read_ws(uid, wid):
            async with factory() as s:
                await apply_rls_workspace_context(s, str(uid), str(wid), settings)
                return [v.vendor_id for v in (await s.scalars(select(VendorORM))).all()]

        res_a, res_b = await asyncio.gather(_read_ws(uid_a, ws_a), _read_ws(uid_b, ws_b))
        assert vnd_a in res_a and vnd_b not in res_a
        assert vnd_b in res_b and vnd_a not in res_b

        # Verify all 20 composite FKs exist in pg_constraint
        expected_fks = {
            "fk_po_ws_vendor",
            "fk_po_items_ws_po",
            "fk_grn_ws_po",
            "fk_grn_ws_vendor",
            "fk_grn_items_ws_grn",
            "fk_grn_items_ws_po_item",
            "fk_inv_ws_batch",
            "fk_inv_ws_vendor",
            "fk_inv_ws_po_num",
            "fk_rec_ws_inv",
            "fk_rec_ws_po",
            "fk_rec_ws_vendor",
            "fk_rec_items_ws_rec",
            "fk_invg_ws_inv",
            "fk_invg_ws_rec",
            "fk_apr_ws_inv",
            "fk_apr_ws_invg",
            "fk_pay_ws_inv",
            "fk_pay_ws_vendor",
            "fk_pay_ws_rel",
        }
        async with factory() as s:
            fk_rows = (
                await s.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE contype = 'f' AND connamespace = 'public'::regnamespace"
                    )
                )
            ).scalars().all()
            assert expected_fks.issubset(set(fk_rows))

        # Cross-workspace UPDATE/DELETE attempt affects 0 rows under RLS
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            upd = await s.execute(
                text("UPDATE vendors SET name = 'Hacked' WHERE vendor_id = :vid"),
                {"vid": vnd_b},
            )
            assert upd.rowcount == 0
            dlt = await s.execute(
                text("DELETE FROM vendors WHERE vendor_id = :vid"),
                {"vid": vnd_b},
            )
            assert dlt.rowcount == 0
            await s.rollback()

        # Audit & payment ledger immutability: UPDATE and DELETE both denied
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            with pytest.raises(DBAPIError):
                await s.execute(text("UPDATE audit_logs SET actor = 'x' WHERE 1=0"))
            await s.rollback()
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            with pytest.raises(DBAPIError):
                await s.execute(text("DELETE FROM payment_records WHERE 1=0"))
            await s.rollback()

        # Invitation replay & expiry enforcement under real PostgreSQL
        from app.services.workspace_service import accept_invitation

        async with factory() as s:
            with pytest.raises(FileExistsError):
                await accept_invitation(
                    s,
                    UserProfileORM(id=uid_new, email=f"new-{tag}@example.com", is_active=True, email_verified=True),
                    raw_token,
                    settings,
                )

        exp_tok = f"exp-{tag}"
        exp_hash = hashlib.sha256(exp_tok.encode()).hexdigest()
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                WorkspaceInvitationORM(
                    id=uuid.uuid4(),
                    invitation_id=f"INVIT-EXP-{tag}",
                    workspace_id=ws_a,
                    email=f"new-{tag}@example.com",
                    role="member",
                    token_hash=exp_hash,
                    status="pending",
                    invited_by=uid_a,
                    expires_at=now - timedelta(minutes=5),
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.commit()

        async with factory() as s:
            with pytest.raises(ValueError, match="expired"):
                await accept_invitation(
                    s,
                    UserProfileORM(id=uid_new, email=f"new-{tag}@example.com", is_active=True, email_verified=True),
                    exp_tok,
                    settings,
                )

        # Scenario 2: member role denied admin/owner operations on real PostgreSQL
        from fastapi import HTTPException
        from app.api.deps import WorkspaceContext, require_workspace_role

        member_checker = require_workspace_role("owner", "admin")
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_new), str(ws_a), settings)
            ws_row = await s.scalar(select(WorkspaceORM).where(WorkspaceORM.id == ws_a))
            if ws_row is not None:
                with pytest.raises(HTTPException) as exc_info:
                    await member_checker(
                        ctx=WorkspaceContext(
                            user=UserProfileORM(
                                id=uid_new,
                                email=f"new-{tag}@example.com",
                                is_active=True,
                                email_verified=True,
                            ),
                            workspace=ws_row,
                            workspace_id=ws_a,
                            role="member",
                        )
                    )
                assert exc_info.value.status_code == 403

        # WSP-DEMO-001 backfill verification (using migration role check or workspace_members)
        mig_url = settings.MIGRATION_DATABASE_URL
        if mig_url:
            mig_engine = create_async_engine(build_asyncpg_url(mig_url), connect_args=_build_connect_args(settings))
            try:
                async with mig_engine.connect() as mc:
                    demo = (
                        await mc.execute(
                            text("SELECT id, workspace_code FROM workspaces WHERE workspace_code = 'WSP-DEMO-001'")
                        )
                    ).first()
                    assert demo is not None
                    assert str(demo.id) == "00000000-0000-4000-8000-000000000001"
            finally:
                await mig_engine.dispose()

        # Semantic embedding pgvector cosine retrieval isolated by workspace
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            vec_rows = (
                await s.execute(
                    text("SELECT embedding_id FROM document_embeddings ORDER BY embedding <=> :qvec LIMIT 5"),
                    {"qvec": str([0.1] * 1024)},
                )
            ).scalars().all()
            assert emb_a in vec_rows
            assert emb_b not in vec_rows
    finally:
        # Clean up only synthetic test rows created by this run (preserve WSP-DEMO-001 and existing staging data)
        if settings.MIGRATION_DATABASE_URL:
            cleanup_engine = create_async_engine(
                build_asyncpg_url(settings.MIGRATION_DATABASE_URL),
                connect_args=_build_connect_args(settings),
            )
            try:
                async with cleanup_engine.begin() as mc:
                    ws_ids = [ws_a, ws_b]
                    uid_ids = [uid_a, uid_b, uid_new]
                    for tbl in (
                        "reconciliations",
                        "goods_receipts",
                        "invoices",
                        "purchase_orders",
                        "document_embeddings",
                        "notifications",
                        "vendors",
                    ):
                        await mc.execute(
                            text(f"DELETE FROM {tbl} WHERE workspace_id = ANY(:wids)"),
                            {"wids": ws_ids},
                        )
                    await mc.execute(
                        text("DELETE FROM workspaces WHERE id = ANY(:wids)"),
                        {"wids": ws_ids},
                    )
                    await mc.execute(
                        text("DELETE FROM user_profiles WHERE id = ANY(:uids)"),
                        {"uids": uid_ids},
                    )
            finally:
                await cleanup_engine.dispose()
        await engine.dispose()


@pytest.mark.asyncio
async def test_pg_workspace_scoped_uniqueness_and_same_workspace_duplicate_rejection():
    """Verify 0014: same GSTIN/PO/Reconciliation/GRN allowed across workspaces, rejected within same workspace."""
    settings = _get_staging_settings()
    engine, factory = await _make_session_factory(settings)

    uid_a = uuid.uuid4()
    uid_b = uuid.uuid4()
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    now = datetime.now(timezone.utc)
    today = now.date()
    tag = uuid.uuid4().hex[:8].upper()

    shared_gstin = "27AABCU9603R1ZM"
    shared_po_num = f"PO-SHARED-{tag}"
    shared_rec_num = f"RECON-SHARED-{tag}"
    shared_grn_num = f"GRN-SHARED-{tag}"

    try:
        for uid, wid, code in ((uid_a, ws_a, f"WSP-UQA-{tag}"), (uid_b, ws_b, f"WSP-UQB-{tag}")):
            async with factory() as s:
                await apply_rls_user_context(s, str(uid), settings, user_email=f"{code.lower()}@example.com")
                s.add(
                    UserProfileORM(
                        id=uid,
                        email=f"{code.lower()}@example.com",
                        full_name=code,
                        is_active=True,
                        email_verified=True,
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.flush()
                s.add(
                    WorkspaceORM(
                        id=wid,
                        workspace_code=code,
                        name=code,
                        slug=code.lower(),
                        owner_user_id=uid,
                        is_demo_workspace=False,
                        is_active=True,
                        settings_json={},
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.flush()
                s.add(
                    WorkspaceMemberORM(
                        id=uuid.uuid4(),
                        workspace_id=wid,
                        user_id=uid,
                        role="owner",
                        status="active",
                        joined_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.commit()

        # Insert identical GSTIN, PO number, GRN number, and Reconciliation number in BOTH workspaces -> MUST SUCCEED
        for label, uid, wid in (("A", uid_a, ws_a), ("B", uid_b, ws_b)):
            async with factory() as s:
                await apply_rls_workspace_context(s, str(uid), str(wid), settings)
                vnd_id = f"VND-{label}-{tag}"
                po_id = f"PO-{label}-{tag}"
                grn_id = f"GRN-{label}-{tag}"
                inv_id = f"INV-{label}-{tag}"
                rec_id = f"REC-{label}-{tag}"
                s.add(
                    VendorORM(
                        vendor_id=vnd_id,
                        workspace_id=wid,
                        name=f"Vendor {label}",
                        gstin=shared_gstin,
                        state_code="27",
                        category="Manufacturing",
                        is_demo_data=False,
                        data_origin="operational",
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.flush()
                s.add(
                    PurchaseOrderORM(
                        po_id=po_id,
                        workspace_id=wid,
                        po_number=shared_po_num,
                        vendor_id=vnd_id,
                        vendor_name=f"Vendor {label}",
                        vendor_gstin=shared_gstin,
                        buyer_state_code="27",
                        issue_date=today,
                        subtotal=Decimal("100.00"),
                        taxable_amount=Decimal("100.00"),
                        tax_amount=Decimal("18.00"),
                        total_amount=Decimal("118.00"),
                        remaining_balance=Decimal("118.00"),
                        status="approved",
                        is_demo_data=False,
                        data_origin="operational",
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.flush()
                s.add(
                    GoodsReceiptORM(
                        grn_id=grn_id,
                        workspace_id=wid,
                        grn_number=shared_grn_num,
                        po_id=po_id,
                        vendor_id=vnd_id,
                        receipt_date=today,
                        received_by="tester",
                        status="FULL",
                        is_demo_data=False,
                        data_origin="operational",
                        created_at=now,
                        updated_at=now,
                    )
                )
                s.add(
                    InvoiceORM(
                        invoice_id=inv_id,
                        workspace_id=wid,
                        vendor_id=vnd_id,
                        invoice_number=f"INVN-{label}-{tag}",
                        po_number=shared_po_num,
                        is_demo_data=False,
                        data_origin="operational",
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.flush()
                s.add(
                    ReconciliationORM(
                        reconciliation_id=rec_id,
                        workspace_id=wid,
                        reconciliation_number=shared_rec_num,
                        invoice_id=inv_id,
                        po_id=po_id,
                        vendor_id=vnd_id,
                        status="MATCHED",
                        review_status="PENDING",
                        is_demo_data=False,
                        data_origin="operational",
                        created_at=now,
                        updated_at=now,
                    )
                )
                await s.commit()

        # Duplicate values within the SAME workspace (Workspace A) MUST BE REJECTED
        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                VendorORM(
                    vendor_id=f"VND-DUP-{tag}",
                    workspace_id=ws_a,
                    name="Dup Vendor",
                    gstin=shared_gstin,
                    state_code="27",
                    category="Test",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                await s.commit()
            await s.rollback()

        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                PurchaseOrderORM(
                    po_id=f"PO-DUP-{tag}",
                    workspace_id=ws_a,
                    po_number=shared_po_num,
                    vendor_id=f"VND-A-{tag}",
                    vendor_name="Vendor A",
                    vendor_gstin=shared_gstin,
                    buyer_state_code="27",
                    issue_date=today,
                    subtotal=Decimal("100.00"),
                    taxable_amount=Decimal("100.00"),
                    tax_amount=Decimal("18.00"),
                    total_amount=Decimal("118.00"),
                    remaining_balance=Decimal("118.00"),
                    status="draft",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                await s.commit()
            await s.rollback()

        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                GoodsReceiptORM(
                    grn_id=f"GRN-DUP-{tag}",
                    workspace_id=ws_a,
                    grn_number=shared_grn_num,
                    po_id=f"PO-A-{tag}",
                    vendor_id=f"VND-A-{tag}",
                    receipt_date=today,
                    received_by="tester",
                    status="FULL",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                await s.commit()
            await s.rollback()

        async with factory() as s:
            await apply_rls_workspace_context(s, str(uid_a), str(ws_a), settings)
            s.add(
                ReconciliationORM(
                    reconciliation_id=f"REC-DUP-{tag}",
                    workspace_id=ws_a,
                    reconciliation_number=shared_rec_num,
                    invoice_id=f"INV-A-{tag}",
                    po_id=f"PO-A-{tag}",
                    vendor_id=f"VND-A-{tag}",
                    status="MATCHED",
                    review_status="PENDING",
                    is_demo_data=False,
                    data_origin="operational",
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                await s.commit()
            await s.rollback()
    finally:
        if settings.MIGRATION_DATABASE_URL:
            cleanup_engine = create_async_engine(
                build_asyncpg_url(settings.MIGRATION_DATABASE_URL),
                connect_args=_build_connect_args(settings),
            )
            try:
                async with cleanup_engine.begin() as mc:
                    ws_ids = [ws_a, ws_b]
                    uid_ids = [uid_a, uid_b]
                    for tbl in ("reconciliations", "goods_receipts", "invoices", "purchase_orders", "vendors"):
                        await mc.execute(
                            text(f"DELETE FROM {tbl} WHERE workspace_id = ANY(:wids)"),
                            {"wids": ws_ids},
                        )
                    await mc.execute(text("DELETE FROM workspaces WHERE id = ANY(:wids)"), {"wids": ws_ids})
                    await mc.execute(text("DELETE FROM user_profiles WHERE id = ANY(:uids)"), {"uids": uid_ids})
            finally:
                await cleanup_engine.dispose()
        await engine.dispose()
