"""Agenda del tablero (AGEN-01) e interruptores de la pantalla nueva."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.security.identity import require_google_account
from app.services import agenda_extraction
from app.services.oauth_storage import OAuthStorage


router = APIRouter(prefix="/agenda", tags=["Agenda"])


@router.get("/flags")
def agenda_flags() -> dict[str, Any]:
    return {
        "status": "ok",
        "new_dashboard": agenda_extraction.new_dashboard_enabled(),
        "agenda_extraction": agenda_extraction.enabled(),
    }


@router.get("")
def agenda(
    days_back: int = Query(default=7, ge=0, le=31),
    days_ahead: int = Query(default=60, ge=1, le=180),
) -> dict[str, Any]:
    _, account = require_google_account()
    from app.schemas.status_values import AGENDA_STATUSES, normalize_row

    payload = agenda_extraction.build_agenda(
        OAuthStorage().client,
        account,
        days_back=days_back,
        days_ahead=days_ahead,
    )
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return {**payload, "items": [
            normalize_row(item, {"status": AGENDA_STATUSES}, "agenda") for item in payload["items"]
        ]}
    return payload
