import json
from typing import Any, Dict, Optional, Tuple, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings

T = TypeVar("T", bound=BaseModel)


class LLMUnavailableError(RuntimeError):
    """Raised when LLM is disabled, unconfigured (e.g. empty API key), or unreachable."""


class LLMRequestError(RuntimeError):
    """Raised when the LLM provider returns an error or invalid structured JSON."""


def is_llm_configured(settings: Settings) -> Tuple[bool, Optional[str]]:
    if not settings.LLM_ENABLED:
        return False, "LLM is disabled (LLM_ENABLED=false)."
    if not settings.LLM_PROVIDER or not settings.LLM_PROVIDER.strip():
        return False, "LLM_PROVIDER is not configured."
    if not settings.LLM_MODEL or not settings.LLM_MODEL.strip():
        return False, "LLM_MODEL is not configured."
    if not settings.LLM_API_KEY or not settings.LLM_API_KEY.strip():
        return False, "LLM_API_KEY is not configured; using deterministic fallback."
    return True, None


def get_llm_status(settings: Settings) -> Dict[str, Any]:
    """Return sanitized LLM configuration status without exposing any API key."""
    configured, reason = is_llm_configured(settings)
    return {
        "enabled": bool(settings.LLM_ENABLED),
        "configured": configured,
        "provider": settings.LLM_PROVIDER.strip() or None,
        "model": settings.LLM_MODEL.strip() or None,
        "api_key_configured": bool(settings.LLM_API_KEY and settings.LLM_API_KEY.strip()),
        "mode": "llm" if configured else "deterministic_fallback",
        "reason": reason,
    }


async def generate_structured_json(
    system_prompt: str,
    user_prompt: str,
    response_model: Type[T],
    settings: Settings,
) -> T:
    """Call the configured LLM provider and validate structured JSON output.

    Never makes a live network call if LLM_API_KEY is missing or LLM_ENABLED is false.
    """
    configured, reason = is_llm_configured(settings)
    if not configured:
        raise LLMUnavailableError(reason or "LLM is not configured.")

    provider = settings.LLM_PROVIDER.strip().lower()
    if provider not in {"openai", "openai_compatible"}:
        raise LLMUnavailableError(
            f"Unsupported LLM_PROVIDER '{provider}' for live calls; using deterministic fallback."
        )

    base_url = (settings.LLM_BASE_URL or "https://api.openai.com/v1").strip().rstrip("/")
    headers = {
        "Authorization": f"Bearer {settings.LLM_API_KEY.strip()}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.LLM_MODEL.strip(),
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    timeout = float(settings.LLM_TIMEOUT_SECONDS)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
    except (httpx.TimeoutException, httpx.ConnectError, OSError) as exc:
        raise LLMUnavailableError(f"LLM endpoint unreachable ({type(exc).__name__}).") from exc

    if resp.status_code >= 400:
        raise LLMRequestError(f"LLM provider returned HTTP {resp.status_code}.")

    try:
        body = resp.json()
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return response_model.model_validate(parsed)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValidationError) as exc:
        raise LLMRequestError(f"Invalid structured LLM response ({type(exc).__name__}).") from exc
