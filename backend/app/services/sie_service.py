from typing import Any, Dict, List, Tuple

import httpx
from sie_sdk import SIEAsyncClient
from sie_sdk.types import Item

from app.core.config import Settings


class SIEUnavailableError(RuntimeError):
    """Raised when SIE is disabled, unconfigured, or unreachable."""


class SIERequestError(RuntimeError):
    """Raised when SIE returns an error or invalid response."""


def is_sie_configured(settings: Settings) -> tuple[bool, str | None]:
    if not settings.SIE_ENABLED:
        return False, "SIE is disabled (SIE_ENABLED=false)."
    if not settings.SIE_BASE_URL or not settings.SIE_BASE_URL.strip():
        return False, "SIE_BASE_URL is not configured."
    base = settings.SIE_BASE_URL.strip()
    if "api.superlinked.com" in base and not (settings.SIE_API_KEY and settings.SIE_API_KEY.strip()):
        return False, "SIE_API_KEY is required for Superlinked Serverless."
    return True, None


def _build_client(settings: Settings) -> SIEAsyncClient:
    configured, reason = is_sie_configured(settings)
    if not configured:
        raise SIEUnavailableError(reason or "SIE is not configured.")

    timeout = float(settings.SIE_TIMEOUT_SECONDS)
    return SIEAsyncClient(
        base_url=settings.SIE_BASE_URL.strip(),
        api_key=settings.SIE_API_KEY.strip() if settings.SIE_API_KEY else None,
        timeout_s=timeout,
        connect_timeout_s=min(5.0, timeout),
        read_timeout_s=timeout,
    )


async def check_sie_status(settings: Settings) -> Dict[str, Any]:
    """Check whether SIE is configured and reachable without exposing credentials."""
    configured, reason = is_sie_configured(settings)
    api_key_configured = bool(settings.SIE_API_KEY and settings.SIE_API_KEY.strip())
    base_url = settings.SIE_BASE_URL.strip() or None
    base_diag = {
        "api_key_configured": api_key_configured,
        "base_url": base_url,
        "timeout_seconds": float(settings.SIE_TIMEOUT_SECONDS),
        "embedding_model": settings.SIE_EMBEDDING_MODEL,
        "reranker_model": settings.SIE_RERANKER_MODEL,
    }
    if not configured:
        return {
            "status": "unavailable",
            "configured": False,
            "reachable": False,
            "reason": reason,
            **base_diag,
        }

    try:
        async with _build_client(settings) as client:
            await client.list_models()
        return {
            "status": "available",
            "configured": True,
            "reachable": True,
            "reason": None,
            **base_diag,
        }
    except (httpx.TimeoutException, httpx.ConnectError, OSError) as exc:
        return {
            "status": "unavailable",
            "configured": True,
            "reachable": False,
            "reason": f"SIE endpoint unreachable ({type(exc).__name__}).",
            **base_diag,
        }
    except Exception as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        reason_msg = (
            f"SIE authentication or request failed (HTTP {status_code})."
            if status_code is not None
            else f"SIE check failed ({type(exc).__name__})."
        )
        return {
            "status": "unavailable",
            "configured": True,
            "reachable": False,
            "reason": reason_msg,
            **base_diag,
        }


async def encode_texts(
    texts: List[str],
    settings: Settings,
    is_query: bool = False,
) -> List[List[float]]:
    """Generate dense embeddings via SIEAsyncClient.encode()."""
    if not texts:
        return []

    items = [Item(text=t) for t in texts]
    try:
        async with _build_client(settings) as client:
            raw = await client.encode(
                model=settings.SIE_EMBEDDING_MODEL,
                items=items if len(items) > 1 else items[0],
                is_query=is_query,
            )
    except SIEUnavailableError:
        raise
    except (httpx.TimeoutException, TimeoutError) as exc:
        raise SIEUnavailableError(f"SIE encode timed out ({type(exc).__name__}).") from exc
    except Exception as exc:
        raise SIERequestError(f"SIE encode failed ({type(exc).__name__}).") from exc

    results = raw if isinstance(raw, list) else [raw]
    vectors: List[List[float]] = []
    for entry in results:
        dense = entry.get("dense") if isinstance(entry, dict) else getattr(entry, "dense", None)
        if dense is None or len(dense) != settings.SIE_EMBEDDING_DIM:
            raise SIERequestError(
                f"Invalid embedding dimension returned (expected {settings.SIE_EMBEDDING_DIM})."
            )
        vectors.append([float(v) for v in dense])
    return vectors


async def rerank_candidates(
    query: str,
    documents: List[str],
    settings: Settings,
) -> List[Tuple[int, float]]:
    """Rerank candidate documents using SIEAsyncClient.score()."""
    if not documents:
        return []

    try:
        async with _build_client(settings) as client:
            raw = await client.score(
                model=settings.SIE_RERANKER_MODEL,
                query=Item(text=query),
                items=[Item(text=doc) for doc in documents],
            )
    except SIEUnavailableError:
        raise
    except (httpx.TimeoutException, TimeoutError) as exc:
        raise SIEUnavailableError(f"SIE score timed out ({type(exc).__name__}).") from exc
    except Exception as exc:
        raise SIERequestError(f"SIE score failed ({type(exc).__name__}).") from exc

    scores = raw.get("scores", []) if isinstance(raw, dict) else getattr(raw, "scores", [])
    ranked: List[Tuple[int, float]] = []
    for entry in scores:
        idx = int(entry["rank"])
        sc = float(entry["score"])
        if 0 <= idx < len(documents):
            ranked.append((idx, sc))
    return ranked
