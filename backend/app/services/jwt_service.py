import time
import uuid
from typing import Any, Dict, List, Optional

import httpx
import jwt
from jwt import PyJWK
from pydantic import BaseModel

from app.core.config import Settings


class AuthenticationError(RuntimeError):
    """Raised when JWT verification fails (fail-closed -> HTTP 401)."""


class VerifiedTokenClaims(BaseModel):
    sub: uuid.UUID
    email: Optional[str] = None
    email_verified: bool = False
    iss: str
    aud: str
    exp: int
    nbf: Optional[int] = None
    kid: Optional[str] = None
    alg: str


class JWKSKeyProvider:
    """Caches Supabase JWKS public keys with TTL and supports key-rotation refresh."""

    def __init__(self) -> None:
        self._keys_by_kid: Dict[str, Any] = {}
        self._fetched_at: float = 0.0

    def clear(self) -> None:
        self._keys_by_kid.clear()
        self._fetched_at = 0.0

    async def _fetch_jwks(self, jwks_url: str, timeout: float = 5.0) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(jwks_url)
        except (httpx.TimeoutException, httpx.ConnectError, OSError) as exc:
            raise AuthenticationError(
                f"JWKS endpoint unreachable ({type(exc).__name__})."
            ) from exc

        if resp.status_code != 200:
            raise AuthenticationError(f"JWKS endpoint returned HTTP {resp.status_code}.")

        try:
            payload = resp.json()
            keys = payload.get("keys", [])
            if not isinstance(keys, list) or not keys:
                raise AuthenticationError("JWKS response contained no signing keys.")
            parsed: Dict[str, Any] = {}
            for k in keys:
                kid = k.get("kid")
                if kid:
                    parsed[str(kid)] = PyJWK.from_dict(k).key
            if not parsed:
                raise AuthenticationError("JWKS keys missing 'kid' identifier.")
            self._keys_by_kid = parsed
            self._fetched_at = time.monotonic()
            return parsed
        except AuthenticationError:
            raise
        except Exception as exc:
            raise AuthenticationError(f"Invalid JWKS payload ({type(exc).__name__}).") from exc

    async def get_signing_key(
        self,
        kid: str,
        jwks_url: str,
        ttl_seconds: int,
    ) -> Any:
        now = time.monotonic()
        cache_stale = not self._keys_by_kid or (now - self._fetched_at) >= ttl_seconds
        if cache_stale:
            await self._fetch_jwks(jwks_url)

        if kid in self._keys_by_kid:
            return self._keys_by_kid[kid]

        # Key rotation check: force one refresh on unknown kid before failing closed
        await self._fetch_jwks(jwks_url)
        if kid not in self._keys_by_kid:
            raise AuthenticationError("JWT signing key ID (kid) not found in JWKS.")
        return self._keys_by_kid[kid]


_jwks_provider = JWKSKeyProvider()


def get_jwks_provider() -> JWKSKeyProvider:
    return _jwks_provider


def _extract_explicit_email_verified(payload: Dict[str, Any]) -> bool:
    """Never treat mere presence of 'email' claim as proof of verification."""
    if payload.get("email_verified") is True:
        return True
    if payload.get("email_confirmed_at"):
        return True
    user_meta = payload.get("user_metadata")
    if isinstance(user_meta, dict) and user_meta.get("email_verified") is True:
        return True
    app_meta = payload.get("app_metadata")
    if isinstance(app_meta, dict) and app_meta.get("email_verified") is True:
        return True
    return False


async def verify_supabase_jwt(
    token: str,
    settings: Settings,
    jwks_provider: Optional[JWKSKeyProvider] = None,
) -> VerifiedTokenClaims:
    """Fail-closed verification of Supabase Access JWT using explicit algorithms only."""
    if not token or not token.strip():
        raise AuthenticationError("Missing bearer token.")

    supabase_url = (settings.SUPABASE_URL or "").strip().rstrip("/")
    if not supabase_url:
        raise AuthenticationError("SUPABASE_URL is not configured; fail-closed.")

    allowed_algs: List[str] = settings.supabase_jwt_algorithms_list
    if not allowed_algs or "HS256" in allowed_algs or "NONE" in allowed_algs:
        # Strict asymmetric JWKS policy (no automatic or insecure HS256/none downgrade)
        allowed_algs = [a for a in allowed_algs if a in {"RS256", "ES256", "RS384", "ES384", "RS512", "ES512"}]
    if not allowed_algs:
        raise AuthenticationError("No allowed asymmetric JWT signing algorithms configured.")

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise AuthenticationError(f"Malformed JWT header ({type(exc).__name__}).") from exc

    alg = str(header.get("alg") or "").upper()
    if alg not in allowed_algs:
        raise AuthenticationError(f"JWT algorithm '{alg}' is not permitted.")

    kid = header.get("kid")
    if not kid or not isinstance(kid, str):
        raise AuthenticationError("JWT header missing required 'kid'.")

    jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
    provider = jwks_provider or _jwks_provider
    signing_key = await provider.get_signing_key(
        kid=kid,
        jwks_url=jwks_url,
        ttl_seconds=int(settings.SUPABASE_JWKS_CACHE_TTL_SECONDS),
    )

    expected_issuer = f"{supabase_url}/auth/v1"
    expected_audience = settings.SUPABASE_JWT_AUDIENCE.strip()

    try:
        decoded = jwt.decode(
            token,
            key=signing_key,
            algorithms=allowed_algs,
            audience=expected_audience,
            issuer=expected_issuer,
            options={
                "require": ["sub", "exp", "iss", "aud"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_nbf": True,
                "verify_iss": True,
                "verify_aud": True,
            },
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationError(f"JWT validation failed ({type(exc).__name__}).") from exc

    try:
        sub_uuid = uuid.UUID(str(decoded["sub"]))
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("JWT 'sub' claim is not a valid UUID.") from exc

    raw_aud = decoded.get("aud")
    aud_str = raw_aud[0] if isinstance(raw_aud, list) and raw_aud else str(raw_aud or "")

    return VerifiedTokenClaims(
        sub=sub_uuid,
        email=decoded.get("email"),
        email_verified=_extract_explicit_email_verified(decoded),
        iss=str(decoded["iss"]),
        aud=aud_str,
        exp=int(decoded["exp"]),
        nbf=int(decoded["nbf"]) if decoded.get("nbf") is not None else None,
        kid=kid,
        alg=alg,
    )
