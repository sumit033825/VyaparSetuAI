from fastapi import APIRouter

from app.core.config import get_settings
from app.core.database import ping_db

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check():
    """Report application and live Supabase PostgreSQL connection status."""
    settings = get_settings()
    db_ok, db_error = await ping_db()
    return {
        "app": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "status": "ok" if db_ok else "degraded",
        "database": "connected" if db_ok else "disconnected",
        "database_error": None if db_ok else db_error,
        "phase": "phase_1_foundation",
        "capabilities": {
            "ocr": "not_implemented_phase_2",
            "sie": "not_implemented_phase_3",
            "ai_agents": "not_implemented_phase_4",
            "gst_live_verification": "unavailable",
        },
    }
