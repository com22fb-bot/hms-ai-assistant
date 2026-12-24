"""Arranque comercial (lic): licencias gratuitas (cortesía) para familiares y conocidos.

Reglas:
- Se otorga/revoca solo desde /admin por correos en ADMIN_EMAILS.
- Reversible: al revocar, la cuenta regresa a estado trial / canceled sin tocar
  Stripe ni generar cobros reales.
- Respeta expiración opcional (expires_at ISO UTC) y guarda nota de motivo.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

logger = logging.getLogger(__name__)

COMPLIMENTARY_PLAN_CODE = "complimentary"


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def is_complimentary_active(
    plan_row: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> bool:
    if not isinstance(plan_row, dict):
        return False
    if str(plan_row.get("plan_code") or "").strip().lower() != COMPLIMENTARY_PLAN_CODE:
        return False
    if str(plan_row.get("status") or "").strip().lower() != "active":
        return False
    expires = _parse_iso(plan_row.get("complimentary_expires_at"))
    if expires is None:
        return True
    ref = now or datetime.now(timezone.utc)
    return expires > ref


def grant_complimentary_license(
    client: Any,
    *,
    user_id: str,
    granted_by: str,
    note: str | None = None,
    expires_at: str | None = None,
) -> dict[str, Any]:
    uid = (user_id or "").strip()
    if not uid:
        raise HTTPException(
            status_code=400,
            detail={"status": "invalid_user", "message": "Falta el ID de usuario."},
        )

    parsed_exp: str | None = None
    if expires_at is not None and str(expires_at).strip():
        dt = _parse_iso(str(expires_at))
        if dt is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "status": "invalid_expires_at",
                    "message": "expires_at debe ser una fecha ISO-8601 válida.",
                },
            )
        parsed_exp = dt.isoformat()

    now_iso = datetime.now(timezone.utc).isoformat()
    clean_note = (note or "").strip()[:300] or "Cortesía Donexto"

    payload = {
        "user_id": uid,
        "plan_code": COMPLIMENTARY_PLAN_CODE,
        "status": "active",
        "period_ends_at": parsed_exp,
        "complimentary_note": clean_note,
        "complimentary_expires_at": parsed_exp,
        "complimentary_granted_by": (granted_by or "").strip().lower()[:160],
        "complimentary_granted_at": now_iso,
        "updated_at": now_iso,
    }
    try:
        client.table("account_plans").upsert(payload, on_conflict="user_id").execute()
    except Exception as error:
        logger.warning("grant_complimentary_license failed", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={
                "status": "complimentary_grant_failed",
                "message": "No se pudo otorgar la licencia de cortesía. Revisa si la migración SQL está aplicada.",
            },
        ) from error

    return {
        "status": "granted",
        "user_id": uid,
        "plan_code": COMPLIMENTARY_PLAN_CODE,
        "plan_status": "active",
        "billing_exempt": True,
        "note": clean_note,
        "expires_at": parsed_exp,
        "granted_by": payload["complimentary_granted_by"],
        "granted_at": now_iso,
    }


def revoke_complimentary_license(
    client: Any,
    *,
    user_id: str,
    revoked_by: str,
) -> dict[str, Any]:
    uid = (user_id or "").strip()
    if not uid:
        raise HTTPException(
            status_code=400,
            detail={"status": "invalid_user", "message": "Falta el ID de usuario."},
        )
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        client.table("account_plans").update(
            {
                "plan_code": "trial",
                "status": "canceled",
                "complimentary_expires_at": now_iso,
                "updated_at": now_iso,
            }
        ).eq("user_id", uid).eq("plan_code", COMPLIMENTARY_PLAN_CODE).execute()
    except Exception as error:
        logger.warning("revoke_complimentary_license failed", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={
                "status": "complimentary_revoke_failed",
                "message": "No se pudo revocar la licencia de cortesía.",
            },
        ) from error

    return {
        "status": "revoked",
        "user_id": uid,
        "plan_code": "trial",
        "plan_status": "canceled",
        "revoked_by": (revoked_by or "").strip().lower()[:160],
        "revoked_at": now_iso,
    }


def list_complimentary_licenses(client: Any) -> list[dict[str, Any]]:
    try:
        resp = (
            client.table("account_plans")
            .select(
                "user_id,plan_code,status,complimentary_note,"
                "complimentary_expires_at,complimentary_granted_by,complimentary_granted_at"
            )
            .eq("plan_code", COMPLIMENTARY_PLAN_CODE)
            .execute()
        )
        rows = getattr(resp, "data", None) or []
        return [
            {
                **row,
                "active": is_complimentary_active(row),
                "billing_exempt": True,
            }
            for row in rows
            if isinstance(row, dict)
        ]
    except Exception:
        logger.info("list_complimentary_licenses_unavailable")
        return []
