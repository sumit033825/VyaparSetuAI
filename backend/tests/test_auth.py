import time
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import apply_rls_user_context, get_db_session
from app.db.models import UserProfileORM
from app.main import app
from app.services.jwt_service import (
    AuthenticationError,
    JWKSKeyProvider,
    verify_supabase_jwt,
)

pytestmark = pytest.mark.no_auth_override


def _generate_rsa_pair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return priv, priv.public_key()


def _make_settings(**overrides):
    defaults = {
        "AUTH_REQUIRED": True,
        "SUPABASE_URL": "https://demo-proj.supabase.co",
        "SUPABASE_JWT_AUDIENCE": "authenticated",
        "SUPABASE_JWT_ALGORITHMS": "RS256,ES256",
        "SUPABASE_JWKS_CACHE_TTL_SECONDS": 3600,
        "DB_APP_ROLE": "vyaparsetu_app",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _sign_rs256(priv, payload, kid="kid-1"):
    return jwt.encode(payload, priv, algorithm="RS256", headers={"kid": kid})


@pytest.mark.asyncio
async def test_jwt_validation_failures_and_no_hs256_downgrade():
    priv, pub = _generate_rsa_pair()
    other_priv, _ = _generate_rsa_pair()
    settings = _make_settings()
    now = int(time.time())
    sub = str(uuid.uuid4())

    provider = JWKSKeyProvider()
    provider._keys_by_kid = {"kid-1": pub}
    provider._fetched_at = time.monotonic()

    base_claims = {
        "sub": sub,
        "email": "user@company.com",
        "email_verified": True,
        "iss": "https://demo-proj.supabase.co/auth/v1",
        "aud": "authenticated",
        "exp": now + 300,
        "nbf": now - 10,
    }

    # Valid RS256 token succeeds
    valid_tok = _sign_rs256(priv, base_claims)
    verified = await verify_supabase_jwt(valid_tok, settings, jwks_provider=provider)
    assert str(verified.sub) == sub
    assert verified.email_verified is True

    # Tampered / wrong signature fails closed
    bad_sig = _sign_rs256(other_priv, base_claims)
    with pytest.raises(AuthenticationError):
        await verify_supabase_jwt(bad_sig, settings, jwks_provider=provider)

    # Expired token fails
    exp_tok = _sign_rs256(priv, {**base_claims, "exp": now - 60})
    with pytest.raises(AuthenticationError):
        await verify_supabase_jwt(exp_tok, settings, jwks_provider=provider)

    # Future nbf token fails
    nbf_tok = _sign_rs256(priv, {**base_claims, "nbf": now + 600})
    with pytest.raises(AuthenticationError):
        await verify_supabase_jwt(nbf_tok, settings, jwks_provider=provider)

    # Wrong issuer fails
    iss_tok = _sign_rs256(priv, {**base_claims, "iss": "https://evil.supabase.co/auth/v1"})
    with pytest.raises(AuthenticationError):
        await verify_supabase_jwt(iss_tok, settings, jwks_provider=provider)

    # Wrong audience fails
    aud_tok = _sign_rs256(priv, {**base_claims, "aud": "anon"})
    with pytest.raises(AuthenticationError):
        await verify_supabase_jwt(aud_tok, settings, jwks_provider=provider)

    # HS256 downgrade strictly rejected even if alg is listed in config
    hs_settings = _make_settings(SUPABASE_JWT_ALGORITHMS="HS256,RS256")
    hs_tok = jwt.encode(base_claims, "some-secret-at-least-32-bytes-long!!", algorithm="HS256", headers={"kid": "kid-1"})
    with pytest.raises(AuthenticationError):
        await verify_supabase_jwt(hs_tok, hs_settings, jwks_provider=provider)


@pytest.mark.asyncio
async def test_email_presence_not_proof_of_verification_and_jwks_rotation():
    priv, pub = _generate_rsa_pair()
    settings = _make_settings()
    now = int(time.time())
    sub = str(uuid.uuid4())

    provider = JWKSKeyProvider()
    provider._keys_by_kid = {"old-kid": pub}
    provider._fetched_at = time.monotonic()

    # Unknown kid triggers one JWKS refresh
    jwk_dict = jwt.algorithms.RSAAlgorithm.to_jwk(pub, as_dict=True)
    jwk_dict["kid"] = "rotated-kid"
    jwk_dict["use"] = "sig"
    mock_resp = MagicMock(status_code=200, json=lambda: {"keys": [jwk_dict]})
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_client.get = AsyncMock(return_value=mock_resp)

    claims_unverified = {
        "sub": sub,
        "email": "unverified@company.com",
        "iss": "https://demo-proj.supabase.co/auth/v1",
        "aud": "authenticated",
        "exp": now + 300,
    }
    tok = _sign_rs256(priv, claims_unverified, kid="rotated-kid")
    with patch("app.services.jwt_service.httpx.AsyncClient", return_value=mock_client):
        verified = await verify_supabase_jwt(tok, settings, jwks_provider=provider)

    assert verified.email == "unverified@company.com"
    assert verified.email_verified is False  # Mere email presence != verified

    # Unreachable JWKS fails closed
    failing_provider = JWKSKeyProvider()
    with patch.object(failing_provider, "_fetch_jwks", side_effect=AuthenticationError("unreachable")):
        with pytest.raises(AuthenticationError):
            await verify_supabase_jwt(tok, settings, jwks_provider=failing_provider)


@pytest.mark.asyncio
async def test_protected_endpoints_401_and_unverified_403_and_profile_endpoints():
    # Ensure no auth overrides exist; provide mock DB session so auth layer runs
    app.dependency_overrides.clear()

    async def _mock_db():
        yield MagicMock()

    app.dependency_overrides[get_db_session] = _mock_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Public status works without token
            st = await client.get("/api/v1/auth/status")
            assert st.status_code == 200
            assert st.json()["provider"] == "supabase"

            # Protected endpoints reject missing Authorization with 401
            r_me = await client.get("/api/v1/auth/me")
            assert r_me.status_code == 401

            r_inv = await client.get("/api/v1/invoices")
            assert r_inv.status_code == 401

            r_fin = await client.get("/api/v1/financial-intelligence/dashboard")
            assert r_fin.status_code == 401
    finally:
        app.dependency_overrides.clear()

    # Unverified user: /auth/me -> 200, business route -> 403
    priv, pub = _generate_rsa_pair()
    now_dt = datetime.now(timezone.utc)
    uid = uuid.uuid4()
    unverified_profile = UserProfileORM(
        id=uid,
        email="pending@company.com",
        full_name="Pending User",
        is_active=True,
        email_verified=False,
        last_login_at=now_dt,
        created_at=now_dt,
        updated_at=now_dt,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=unverified_profile)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    tok = _sign_rs256(
        priv,
        {
            "sub": str(uid),
            "email": "pending@company.com",
            "iss": "https://demo-proj.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 300,
        },
    )

    async def override_db():
        yield session

    app.dependency_overrides[get_db_session] = override_db
    settings = _make_settings()
    try:
        with patch("app.api.deps.get_settings", return_value=settings), patch(
            "app.services.jwt_service.JWKSKeyProvider.get_signing_key", AsyncMock(return_value=pub)
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                me_resp = await client.get(
                    "/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}
                )
                assert me_resp.status_code == 200
                assert me_resp.json()["email_verified"] is False

                biz_resp = await client.get(
                    "/api/v1/invoices", headers={"Authorization": f"Bearer {tok}"}
                )
                assert biz_resp.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_apply_rls_user_context_executes_role_and_user_id():
    mock_session = AsyncMock(spec=AsyncSession)
    uid = str(uuid.uuid4())
    await apply_rls_user_context(mock_session, uid, _make_settings())
    assert mock_session.execute.await_count == 2
    first_sql = str(mock_session.execute.await_args_list[0].args[0])
    second_sql = str(mock_session.execute.await_args_list[1].args[0])
    assert "SET LOCAL ROLE vyaparsetu_app" in first_sql
    assert "app.current_user_id" in second_sql
    assert mock_session.execute.await_args_list[1].args[1] == {"uid": uid}


@pytest.mark.asyncio
async def test_inactive_user_403_and_invalid_sub_401():
    priv, pub = _generate_rsa_pair()
    settings = _make_settings()
    now_dt = datetime.now(timezone.utc)
    uid = uuid.uuid4()

    # Invalid sub (non-UUID) -> AuthenticationError (401)
    bad_sub_tok = _sign_rs256(
        priv,
        {
            "sub": "not-a-uuid",
            "iss": "https://demo-proj.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 300,
        },
    )
    provider = JWKSKeyProvider()
    provider._keys_by_kid = {"kid-1": pub}
    provider._fetched_at = time.monotonic()
    with pytest.raises(AuthenticationError, match="UUID"):
        await verify_supabase_jwt(bad_sub_tok, settings, jwks_provider=provider)

    # Inactive user -> 403
    inactive_profile = UserProfileORM(
        id=uid,
        email="inactive@company.com",
        full_name="Inactive User",
        is_active=False,
        email_verified=True,
        last_login_at=now_dt,
        created_at=now_dt,
        updated_at=now_dt,
    )
    session = MagicMock()
    session.scalar = AsyncMock(return_value=inactive_profile)
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    tok = _sign_rs256(
        priv,
        {
            "sub": str(uid),
            "email": "inactive@company.com",
            "email_verified": True,
            "iss": "https://demo-proj.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 300,
        },
    )

    async def override_db():
        yield session

    app.dependency_overrides[get_db_session] = override_db
    try:
        with patch("app.api.deps.get_settings", return_value=settings), patch(
            "app.services.jwt_service.JWKSKeyProvider.get_signing_key", AsyncMock(return_value=pub)
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.get(
                    "/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}
                )
                assert resp.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_concurrent_requests_do_not_leak_user_identity():
    import asyncio

    priv, pub = _generate_rsa_pair()
    settings = _make_settings()
    now_dt = datetime.now(timezone.utc)
    uid_a = uuid.uuid4()
    uid_b = uuid.uuid4()

    prof_a = UserProfileORM(
        id=uid_a, email="a@company.com", full_name="User A", is_active=True, email_verified=True,
        last_login_at=now_dt, created_at=now_dt, updated_at=now_dt,
    )
    prof_b = UserProfileORM(
        id=uid_b, email="b@company.com", full_name="User B", is_active=True, email_verified=True,
        last_login_at=now_dt, created_at=now_dt, updated_at=now_dt,
    )

    tok_a = _sign_rs256(
        priv,
        {"sub": str(uid_a), "email": "a@company.com", "email_verified": True,
         "iss": "https://demo-proj.supabase.co/auth/v1", "aud": "authenticated", "exp": int(time.time()) + 300},
    )
    tok_b = _sign_rs256(
        priv,
        {"sub": str(uid_b), "email": "b@company.com", "email_verified": True,
         "iss": "https://demo-proj.supabase.co/auth/v1", "aud": "authenticated", "exp": int(time.time()) + 300},
    )

    async def fake_sync(_session, claims, _settings):
        return prof_a if claims.sub == uid_a else prof_b

    async def override_db():
        yield MagicMock()

    app.dependency_overrides[get_db_session] = override_db
    try:
        with patch("app.api.deps.get_settings", return_value=settings), patch(
            "app.services.jwt_service.JWKSKeyProvider.get_signing_key", AsyncMock(return_value=pub)
        ), patch("app.api.deps.sync_user_profile", side_effect=fake_sync):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                ra, rb = await asyncio.gather(
                    client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_a}"}),
                    client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_b}"}),
                )
                assert ra.status_code == 200 and ra.json()["user_id"] == str(uid_a)
                assert rb.status_code == 200 and rb.json()["user_id"] == str(uid_b)
    finally:
        app.dependency_overrides.clear()
