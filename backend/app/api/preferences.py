from __future__ import annotations

from typing import Any

from fastapi import APIRouter
import logging
from fastapi import HTTPException
logger = logging.getLogger(__name__)

from pydantic import BaseModel

from app.services.preferences_service import load_preferences, store_preferences


router = APIRouter(prefix="/preferences", tags=["Preferences"])


class PreferencesBody(BaseModel):
    preferences: dict[str, Any]


@router.get("")
def read_preferences() -> dict[str, Any]:
    return {"status": "ok", "preferences": load_preferences()}


@router.put("")
def write_preferences(body: PreferencesBody) -> dict[str, Any]:
    try:
        return {"status": "ok", "preferences": store_preferences(body.preferences)}
    except HTTPException:
        raise
    except Exception as error:
        from app.services.resilience import error_location
        from app.services.supabase_retry import error_code, is_transient_supabase_error

        logger.warning(
            "PUT /preferences failed err=%s code=%s at=%s",
            type(error).__name__, error_code(error), error_location(error),
        )
        if is_transient_supabase_error(error):
            raise HTTPException(
                status_code=503,
                detail={
                    "status": "temporarily_unavailable",
                    "message": "No pudimos guardar tus preferencias en este momento. Inténtalo de nuevo.",
                },
                headers={"Retry-After": "3"},
            ) from error
        raise HTTPException(
            status_code=500,
            detail={
                "status": "preferences_save_failed",
                "message": "No pudimos guardar tus preferencias. Inténtalo de nuevo.",
            },
        ) from error
